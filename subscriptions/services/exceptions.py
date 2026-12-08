class CbrApiError(Exception):
    """The CBR API is unreachable or returned an invalid response."""


class RatesUnavailable(Exception):
    """No currency rates can be obtained: the API failed and the database is empty."""
