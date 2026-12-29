class NoStaleFilesMiddleware:
    """Tell the browser to re-check our pages, scripts and styles every time.

    Without this a browser may keep an OLD copy of a script for days (it guesses how long a
    file stays fresh). A new page then runs together with an old script and nothing works.
    "no-cache" does not stop caching: the browser still asks "has it changed?" and gets a quick
    "no, use your copy" when it has not."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        if request.path.startswith(('/static/', '/app/')):
            response['Cache-Control'] = 'no-cache'
        return response
