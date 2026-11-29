# Deployment runbook

1. Provision a dedicated PostgreSQL service, a dedicated application login and a restricted filesystem for media and private verification files. Keep development fixtures and the local .pgdata directory out of deployments. Use platform backups to protect database and both upload directories. Rehearse a restore.
2. Install requirements in a virtual environment. Set DJANGO_ENV=production, a unique high-entropy DJANGO_SECRET_KEY, DJANGO_ALLOWED_HOSTS, PUBLIC_ORIGIN with https, PGHOST, PGPORT, PGDATABASE, PGUSER and PGPASSWORD through the host's secret store.
3. Configure EMAIL_BACKEND=django.core.mail.backends.smtp.EmailBackend, EMAIL_HOST, EMAIL_PORT, EMAIL_HOST_USER, EMAIL_HOST_PASSWORD and DEFAULT_FROM_EMAIL. Test delivery to accounts you control.
4. Run migrate, collectstatic --noinput and check --deploy. Create the first superuser interactively. Grant model permissions to staff by operational responsibility. Approve and verify records separately after reviewing the original source.
5. Start the WSGI service behind TLS. On Windows, use waitress-serve --listen=127.0.0.1:8080 config.wsgi:application. Configure the trusted reverse proxy so the application receives an accurate HTTPS scheme and client address. Strip incoming forwarded headers at the boundary and verify HTTPS redirects before enabling traffic.
6. Serve public uploads from a separate media origin or non-executable media directory. Keep private/ outside every public media/static mapping. Use download-only responses for protected verification documents.
7. Use a shared cache and edge rate limits for a multi-worker deployment. The included default cache is process-local. Configure monitoring for HTTP errors, SMTP failures, database health and storage capacity.
8. Import reviewed WordPress content into staging, compare counts and Unicode URLs, verify original-to-new URL redirects, complete responsive and accessibility checks, and exercise registration, approval and booking with separate accounts.
9. Confirm billing currency, prices, renewal rules and merchant credentials before enabling paid checkout. Existing plan requests record intent. An external gateway transaction must be verified before granting paid entitlements. Do not migrate demo pricing or screenshot contact details as current operational data.
10. Retain the original WordPress deployment until a separate cutover and rollback window is approved. Use the pre-cutover database snapshot and DNS/reverse-proxy configuration for rollback.

