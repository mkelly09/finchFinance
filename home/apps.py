from django.apps import AppConfig


class HomeConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'home'

    def ready(self):
        """
        Import signal handlers when the app is ready.
        This ensures all signals are registered and active.
        """
        import home.signals  # noqa
        import home.month_lock  # noqa
        import home.months  # noqa  (FF-51: a new login starts on this month)
        import home.receipts  # noqa  (FF-60: a receipt file goes with its last link)
