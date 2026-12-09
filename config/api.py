from django.db import IntegrityError, transaction
from rest_framework import mixins, permissions, serializers, viewsets
from django.core.exceptions import ValidationError as DomainError, PermissionDenied
from rest_framework.routers import DefaultRouter
from rest_framework.decorators import action
from rest_framework.response import Response
from billing.models import PatientPayment, PatientPlan, PatientSubscription
from billing.patients import features, submit_receipt
from care.services import reserve, submit_review, update_booking, visible_appointments
from care.models import Favorite, Notification
from directory.models import Disease, Symptom
from directory.contact import whatsapp_link, phone_digits

from accounts.models import User
from billing.models import Subscription
from care.forms import BookingForm
from care.models import Appointment, Review
from care.views import alert
from directory.models import (
    Doctor,
    Chamber,
    Hospital,
    Specialty,
    Division,
    District,
    Upazila,
)
from directory.search import search
from publishing.models import Article, Contact


def public_resource(
    model, fields, queryset=None, search_fields=("name", "name_bn"), resource_name=None
):
    meta = type("Meta", (), {"model": model, "fields": fields})
    serializer = type(
        (resource_name or model.__name__) + "Serializer",
        (serializers.ModelSerializer,),
        {"Meta": meta},
    )
    return type(
        model.__name__ + "ViewSet",
        (viewsets.ReadOnlyModelViewSet,),
        {
            "serializer_class": serializer,
            "queryset": queryset if queryset is not None else model.objects.all(),
            "permission_classes": [permissions.AllowAny],
            "search_fields": search_fields,
            "ordering_fields": fields,
        },
    )


DoctorResource = public_resource(
    Doctor,
    [
        "id",
        "slug",
        "name",
        "name_bn",
        "specialty",
        "additional_specialties",
        "hospital",
        "degrees",
        "designation",
        "photo",
        "experience",
        "location",
        "about",
        "services",
        "phone",
        "whatsapp",
        "website",
        "consultation_types",
        "min_fee",
        "max_fee",
        "verified",
        "featured",
    ],
    Doctor.public(),
)


class PublicDoctorSerializer(DoctorResource.serializer_class):
    whatsapp = serializers.SerializerMethodField()
    average_rating = serializers.FloatField(read_only=True, default=None)
    review_count = serializers.IntegerField(read_only=True, default=0)

    class Meta(DoctorResource.serializer_class.Meta):
        fields = DoctorResource.serializer_class.Meta.fields + [
            "average_rating",
            "review_count",
        ]

    def get_whatsapp(self, obj) -> str:
        rights = self.context.get("rights", set())
        return phone_digits(obj.whatsapp) if whatsapp_link(obj, rights) else ""


class DoctorViewSet(DoctorResource):
    serializer_class = PublicDoctorSerializer

    def get_serializer_context(self):
        return {**super().get_serializer_context(), "rights": features(self.request.user)}

    def get_queryset(self):
        from django.db.models import F

        return search(self.request.query_params).annotate(average_rating=F("score"))


class AppointmentSerializer(serializers.ModelSerializer):
    age = serializers.IntegerField(min_value=0, max_value=120, required=True)
    gender = serializers.ChoiceField(choices=("Female", "Male", "Other", "Prefer not to say"), required=True)
    payment_status = serializers.CharField(source="payment.status", read_only=True, default=None)
    checkout_url = serializers.SerializerMethodField()

    def get_checkout_url(self, booking):
        from django.urls import reverse
        request = self.context["request"]
        if booking.patient_id == request.user.pk and hasattr(booking, "payment"):
            return reverse("appointment-checkout", args=[booking.pk])
        return None

    class Meta:
        model = Appointment
        fields = [
            "id",
            "chamber",
            "start",
            "consultation",
            "visit",
            "name",
            "phone",
            "email",
            "age",
            "gender",
            "message",
            "status",
            "fee",
            "payment_status",
            "checkout_url",
        ]
        read_only_fields = ["status", "fee"]

    def validate(self, attrs):
        doctor = attrs["chamber"].doctor
        if not Doctor.public().filter(pk=doctor.pk).exists():
            raise serializers.ValidationError("This doctor is unavailable.")
        data = dict(attrs, chamber=attrs["chamber"].pk)
        form = BookingForm(data, doctor=doctor)
        if not form.is_valid():
            raise serializers.ValidationError(form.errors)
        return attrs


class AppointmentViewSet(mixins.CreateModelMixin, viewsets.ReadOnlyModelViewSet):
    serializer_class = AppointmentSerializer
    queryset = Appointment.objects.none()

    def get_queryset(self):
        from django.db.models import Q

        user = self.request.user
        return (
            visible_appointments(user, features(user)).order_by("-start")
            if user.is_authenticated
            else self.queryset
        )

    def create(self, request, *args, **kwargs):
        if "booking" not in features(request.user):
            raise PermissionDenied
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            booking = reserve(request.user, serializer.validated_data)
        except DomainError as exc:
            raise serializers.ValidationError(exc.messages)
        return Response(self.get_serializer(booking).data, status=201)

    @action(detail=True, methods=["post"])
    def transition(self, request, pk=None):
        booking = self.get_object()
        state = request.data.get("status")
        if not isinstance(state, str):
            raise serializers.ValidationError({"status": "Choose a status."})
        start = None
        if state == "rescheduled":
            start = serializers.DateTimeField().run_validation(request.data.get("start"))
        try:
            booking = update_booking(booking.pk, request.user, state, start)
        except DomainError as exc:
            raise serializers.ValidationError(exc.messages)
        return Response(self.get_serializer(booking).data)


class ContactSerializer(serializers.ModelSerializer):
    class Meta:
        model = Contact
        fields = ["name", "email", "phone", "subject", "message"]


class ContactViewSet(mixins.CreateModelMixin, viewsets.GenericViewSet):
    permission_classes = [permissions.AllowAny]
    serializer_class = ContactSerializer

    def perform_create(self, serializer):
        from django.core.mail import mail_admins

        obj = serializer.save()
        mail_admins(
            "New website contact",
            f"Review contact message #{obj.pk} in administration.",
            fail_silently=True,
        )


class AccountSerializer(serializers.ModelSerializer):
    features = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = ["id", "username", "first_name", "last_name", "phone", "email", "role", "features"]
        read_only_fields = ["username", "email", "role", "features"]

    def get_features(self, obj) -> list[str]:
        return sorted(features(obj))


class RegisterSerializer(serializers.Serializer):
    username = serializers.CharField(max_length=150)
    email = serializers.EmailField()
    password = serializers.CharField(write_only=True, min_length=8)


class AccountViewSet(mixins.UpdateModelMixin, viewsets.ReadOnlyModelViewSet):
    serializer_class = AccountSerializer
    queryset = User.objects.none()

    def get_queryset(self):
        return User.objects.filter(pk=self.request.user.pk).order_by("pk")

    @action(detail=False, methods=["get"], permission_classes=[permissions.IsAuthenticated])
    def me(self, request):
        return Response(self.get_serializer(request.user).data)

    @action(
        detail=False,
        methods=["post"],
        permission_classes=[permissions.AllowAny],
        serializer_class=RegisterSerializer,
    )
    def register(self, request):
        from accounts.views import Signup, send_activation

        serializer = RegisterSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        form = Signup(
            {
                "username": serializer.validated_data["username"],
                "email": serializer.validated_data["email"],
                "password1": serializer.validated_data["password"],
                "password2": serializer.validated_data["password"],
            }
        )
        if not form.is_valid():
            raise serializers.ValidationError(form.errors)
        user = form.save_pending()
        send_activation(user)
        return Response(
            {"id": user.pk, "username": user.username, "status": "activation_pending"},
            status=201,
        )


class SubscriptionViewSet(
    public_resource(
        Subscription, ["id", "doctor", "plan", "starts", "expires"], search_fields=()
    )
):
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        return Subscription.objects.filter(doctor__owner=self.request.user).order_by(
            "-starts"
        )


class ReviewSerializer(serializers.ModelSerializer):
    doctor = serializers.PrimaryKeyRelatedField(queryset=Doctor.public())
    appointment = serializers.IntegerField(required=False, write_only=True, min_value=1)

    class Meta:
        model = Review
        fields = ["id", "doctor", "appointment", "rating", "communication", "professionalism", "waiting_time", "visit_cost", "availability", "body", "created"]


class ReviewViewSet(mixins.CreateModelMixin, viewsets.ReadOnlyModelViewSet):
    permission_classes = [permissions.IsAuthenticatedOrReadOnly]
    serializer_class = ReviewSerializer
    queryset = Review.objects.filter(
        approved=True, doctor__in=Doctor.public()
    ).order_by("pk")
    search_fields = ["body"]
    ordering_fields = ["id", "rating"]

    def perform_create(self, serializer):
        values = serializer.validated_data.copy()
        doctor = values.pop("doctor")
        visit = values.pop("appointment", None)
        try:
            serializer.instance = submit_review(self.request.user, doctor, values, visit)
        except DomainError as exc:
            raise serializers.ValidationError(exc.messages)


class PaymentSerializer(serializers.ModelSerializer):
    plan = serializers.PrimaryKeyRelatedField(queryset=PatientPlan.objects.filter(active=True))
    class Meta:
        model = PatientPayment
        fields = ["id","plan","reference","provider","amount","days","status","created"]
        read_only_fields = ["amount","days","status","created"]

    def create(self, data):
        data["reference"] = data["reference"].strip().upper()
        try:
            return submit_receipt(self.context["request"].user, **data)
        except DomainError as exc:
            raise serializers.ValidationError(exc.messages)


class PatientPaymentViewSet(mixins.CreateModelMixin, viewsets.ReadOnlyModelViewSet):
    serializer_class = PaymentSerializer
    queryset = PatientPayment.objects.none()

    def get_queryset(self):
        return PatientPayment.objects.filter(patient_id=self.request.user.pk)


class PrivateRows(viewsets.ReadOnlyModelViewSet):
    owner_field = "patient_id"

    def get_queryset(self):
        return self.queryset.model.objects.filter(**{self.owner_field: self.request.user.pk}).order_by("-pk")


class FavoriteSerializer(serializers.ModelSerializer):
    doctor = serializers.PrimaryKeyRelatedField(queryset=Doctor.public())
    class Meta:
        model = Favorite
        fields = ["id","doctor"]


class FavoriteViewSet(mixins.CreateModelMixin, mixins.DestroyModelMixin, PrivateRows):
    queryset = Favorite.objects.none()
    serializer_class = FavoriteSerializer

    def perform_create(self, serializer):
        serializer.instance, _ = Favorite.objects.get_or_create(patient=self.request.user, **serializer.validated_data)


class NotificationViewSet(PrivateRows):
    owner_field = "user_id"
    queryset = Notification.objects.none()
    serializer_class = public_resource(Notification, ["id", "event", "message", "message_bn", "created", "read_at"]).serializer_class


class MembershipViewSet(PrivateRows):
    owner_field = "payment__patient_id"
    queryset = PatientSubscription.objects.none()
    serializer_class = public_resource(PatientSubscription, ["id","payment","starts","expires","status"]).serializer_class


router = DefaultRouter()
router.register("favorites", FavoriteViewSet)
router.register("payments", PatientPaymentViewSet)
router.register("notifications", NotificationViewSet)
router.register("patient-subscriptions", MembershipViewSet)
router.register("patients", AccountViewSet, "api-patients")
router.register("patient-plans", public_resource(PatientPlan, ["id","label","price_bdt","days","instructions","booking","availability","direct_contact","enhanced_profile","priority","support","history"], PatientPlan.objects.filter(active=True).order_by("pk"), ("label",)))
for resource, model in [("symptoms", Symptom), ("diseases", Disease)]:
    fields = ["id","name","name_bn","slug","synonyms","urgent","specialties"]
    if model == Disease:
        fields.append("symptoms")
    router.register(resource, public_resource(model, fields, search_fields=("name","name_bn","synonyms")))

router.register("reviews", ReviewViewSet, "api-reviews")
router.register("doctors", DoctorViewSet, "api-doctor")
router.register("auth", AccountViewSet, "api-auth")
router.register("accounts", AccountViewSet)
router.register("appointments", AppointmentViewSet)
router.register("subscriptions", SubscriptionViewSet, "api-subscription")
router.register("contact", ContactViewSet, "api-contact")
class ChamberResourceSerializer(serializers.ModelSerializer):
    whatsapp = serializers.SerializerMethodField()

    class Meta:
        model = Chamber
        fields = [
            "id",
            "doctor",
            "name",
            "address",
            "fee",
            "phone",
            "whatsapp",
            "location",
            "area",
            "map_url",
            "instructions",
        ]

    def get_whatsapp(self, obj) -> str:
        rights = self.context.get("rights", set())
        return phone_digits(obj.whatsapp) if whatsapp_link(obj, rights) else ""


class ChamberViewSet(viewsets.ReadOnlyModelViewSet):
    permission_classes = [permissions.AllowAny]
    serializer_class = ChamberResourceSerializer
    queryset = Chamber.objects.filter(
        active=True, doctor__in=Doctor.public()
    ).order_by("pk")
    search_fields = ("name", "address")
    ordering_fields = ["id", "doctor", "name", "fee"]

    def get_serializer_context(self):
        return {**super().get_serializer_context(), "rights": features(self.request.user)}

    @action(detail=True, methods=["get"])
    def slots(self, request, pk=None):
        from care.availability import slots as chamber_slots

        return chamber_slots(request._request, int(pk))


router.register("chambers", ChamberViewSet, "api-chambers")
for path, model, fields, qs, text_fields in [
    (
        "specialties",
        Specialty,
        ["id", "slug", "name", "name_bn", "description"],
        Specialty.objects.all(),
        ("name", "name_bn"),
    ),
    (
        "hospitals",
        Hospital,
        [
            "id",
            "slug",
            "name",
            "name_bn",
            "address",
            "location",
            "phone",
            "description",
            "verified",
        ],
        Hospital.objects.all(),
        ("name", "name_bn"),
    ),
    (
        "locations",
        Division,
        ["id", "slug", "name", "name_bn"],
        Division.objects.all(),
        ("name", "name_bn"),
    ),
    (
        "districts",
        District,
        ["id", "division", "name", "name_bn"],
        District.objects.all(),
        ("name", "name_bn"),
    ),
    (
        "upazilas",
        Upazila,
        ["id", "district", "name", "name_bn"],
        Upazila.objects.all(),
        ("name", "name_bn"),
    ),
    *[
        (
            kind,
            Article,
            ["id", "slug", "name", "name_bn", "body", "description", "updated"],
            Article.objects.filter(kind=kind, published=True),
            ("name", "name_bn", "body"),
        )
        for kind in ("blog", "services")
    ],
]:
    router.register(
        path,
        public_resource(model, fields, qs, text_fields, path.title()),
        "api-" + path,
    )
