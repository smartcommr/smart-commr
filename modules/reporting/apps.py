from django.apps import AppConfig


class ReportingConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "reporting"
    verbose_name = "Reporting"

    def ready(self):
        # Field reports (rep01/rep02/rep05) are reviewed in the Studio, not the
        # generic queue: register their ingest handlers and surface ownership with
        # the workflow layer, and the deferred-community link (W-REP-008).
        from .ingest import register_reporting_handlers

        register_reporting_handlers()

        # REP-03 payment sheets filed from the field are reviewed in the payments
        # tool, not the generic queue (W-REP-013): register the ingest handler, the
        # surface ownership, the payload checks, and the attendance subscription that
        # validates a held sheet when its session commits.
        from .payment_ingest import register_payment_handlers

        register_payment_handlers()
