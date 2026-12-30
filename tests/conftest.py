import httpx
import pytest

from llmstxt_studio.fetch import Fetcher

SITE = "https://shop.test"


def html(title, description="", body="", head=""):
    meta = f'<meta name="description" content="{description}">' if description else ""
    return (
        f"<!doctype html><html lang='en'><head><title>{title}</title>{meta}{head}</head>"
        f"<body><nav><a href='/login'>Login</a></nav><main>{body}</main></body></html>"
    )


@pytest.fixture
def make_fetcher():
    """A real Fetcher on a fake network. Unknown addresses answer 404."""

    def build(pages, **options):
        log = []

        def handle(request):
            url = str(request.url)
            log.append(url)
            found = pages.get(url)
            if found is None:
                return httpx.Response(404, text="nope", headers={"content-type": "text/plain"})
            if isinstance(found, httpx.Response):
                return found
            kind = "text/html" if found.lstrip().startswith("<!doctype") else "text/plain"
            return httpx.Response(200, text=found, headers={"content-type": kind})

        client = httpx.Client(transport=httpx.MockTransport(handle), follow_redirects=True)
        fetcher = Fetcher(delay=0, client=client, **options)
        fetcher.log = log
        return fetcher

    return build


@pytest.fixture
def shop():
    """A small shop with a sitemap."""
    paths = ["/", "/help/returns", "/help/shipping", "/about", "/login"]
    rows = "".join(f"<url><loc>{SITE}{p}</loc></url>" for p in paths)
    return {
        f"{SITE}/robots.txt": f"User-agent: *\nDisallow: /private\nSitemap: {SITE}/sitemap.xml",
        f"{SITE}/sitemap.xml": f"<urlset xmlns='http://www.sitemaps.org/schemas/sitemap/0.9'>"
        f"{rows}</urlset>",
        f"{SITE}/": html("Tea Shop", "Loose leaf tea from Boseong, shipped worldwide."),
        f"{SITE}/help/returns": html(
            "Returns | Tea Shop",
            "Send tea back within 30 days.",
            "<h1>Returns</h1><h2>Opened tea tins</h2><p>x</p><h2>Refund timing by card</h2>",
        ),
        f"{SITE}/help/shipping": html(
            "Shipping | Tea Shop",
            "Delivery times and costs.",
            "<h1>Shipping</h1><h2>Customs duties abroad</h2><h2>Tracking a parcel</h2>",
        ),
        f"{SITE}/about": html("About | Tea Shop", "Who we are."),
    }
