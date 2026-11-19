from django.apps import AppConfig


class WorkflowConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "workflow"
    verbose_name = "Workflow"

    def ready(self):
        # `projects` publishes `community.materialized` when an approved mob04
        # becomes a Community; this module links the records that were captured
        # against it before it existed (W-SYS-026).
        #
        # Through the event bus rather than a direct call, because `projects` is
        # the *lower* layer: it may not import `workflow`, and inverting that
        # would break the one-directional import graph the architecture rests on
        # (W-BE-001). `common.events` exists for exactly this direction, and it
        # swallows subscriber failures — so a back-fill that goes wrong can never
        # roll back the approval that triggered it.
        from common import events

        from .services import _on_community_materialized, register_refdata_reference_checkers, register_workflow_display_resolvers

        events.subscribe("community.materialized", _on_community_materialized)

        # Teach forms_engine how to name a submission another submission points at
        # (MOB-10's `assessment` field). forms_engine is the lower layer, so the
        # knowledge has to travel this way round — same inversion `projects` uses
        # to teach `identity` how to name a project.
        register_workflow_display_resolvers()

        # A submission's reference fields hold geo / registry ids in JSON, where no FK
        # guards them — refdata asks before it hard-deletes one.
        register_refdata_reference_checkers()
