from django.apps import AppConfig


class FormsEngineConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "forms_engine"
    verbose_name = "Forms Engine"

    def ready(self):
        """Tell refdata which option lists a published document depends on.

        An option list is reference data, but a *bound* one is also part of a
        published form's contract: its codes are what `validate` checks against. So
        removing one under a live document would leave that field unvalidatable.
        refdata cannot see documents (it is the lower layer), so it asks through the
        reference-checker seam.
        """
        from refdata.services import register_reference_checker

        from .services import bound_option_list_usage

        register_reference_checker("OptionList", bound_option_list_usage)
