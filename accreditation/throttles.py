from rest_framework.throttling import AnonRateThrottle, UserRateThrottle

class LoginThrottle(AnonRateThrottle):
    """
    Limits login attempts to 5 per minute per IP address.
    """
    scope = 'login'


class AccountDeleteThrottle(UserRateThrottle):
    """
    Limits password guessing on the authenticated self-service deletion endpoint.
    Keyed by user id so a stolen token cannot be used to brute-force the
    account's password.
    """
    scope = 'account_delete'