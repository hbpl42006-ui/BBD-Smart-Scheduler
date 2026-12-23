class NoIndexMiddleware:
    """Tell search engines never to index anything the backend serves (API, PDF downloads, admin).

    One place for every response, so no single view has to remember it."""
    PREFIXES = ('/api/', '/admin/', '/static/', '/media/')

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        if request.path.startswith(self.PREFIXES) and 'X-Robots-Tag' not in response:
            response['X-Robots-Tag'] = 'noindex, nofollow'
        return response
