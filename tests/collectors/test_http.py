import httpx
import pytest
import respx

from stajbot.collectors.http import HttpClient, HttpError, HttpStatusError, RobotsDisallowed
from stajbot.config import HttpSettings

BASE = "https://site.example"


@respx.mock
async def test_get_json_when_robots_missing(http: HttpClient):
    respx.get(f"{BASE}/robots.txt").respond(404)
    respx.get(f"{BASE}/api/jobs").respond(json={"jobs": [1, 2]})

    assert await http.get_json(f"{BASE}/api/jobs") == {"jobs": [1, 2]}


@respx.mock
async def test_robots_disallow_blocks_request(http: HttpClient):
    respx.get(f"{BASE}/robots.txt").respond(text="User-agent: *\nDisallow: /private\n")
    private = respx.get(f"{BASE}/private/list").respond(200)
    respx.get(f"{BASE}/public").respond(text="ok")

    with pytest.raises(RobotsDisallowed):
        await http.get(f"{BASE}/private/list")
    assert not private.called
    assert await http.get_text(f"{BASE}/public") == "ok"


@respx.mock
async def test_robots_is_cached(http: HttpClient):
    robots = respx.get(f"{BASE}/robots.txt").respond(404)
    respx.get(f"{BASE}/a").respond(200)
    await http.get(f"{BASE}/a")
    await http.get(f"{BASE}/a")
    assert robots.call_count == 1


@respx.mock
async def test_robots_403_disallows_everything(http: HttpClient):
    respx.get(f"{BASE}/robots.txt").respond(403)
    with pytest.raises(RobotsDisallowed):
        await http.get(f"{BASE}/a")


@respx.mock
async def test_check_robots_can_be_skipped(http: HttpClient):
    robots = respx.get(f"{BASE}/robots.txt").respond(403)
    respx.get(f"{BASE}/api").respond(json=[])
    assert await http.get_json(f"{BASE}/api", check_robots=False) == []
    assert not robots.called


@respx.mock
async def test_retries_on_503_then_succeeds(http: HttpClient, fake_clock):
    respx.get(f"{BASE}/robots.txt").respond(404)
    route = respx.get(f"{BASE}/a").mock(
        side_effect=[httpx.Response(503), httpx.Response(200, text="ok")]
    )
    assert await http.get_text(f"{BASE}/a") == "ok"
    assert route.call_count == 2
    assert 1.0 in fake_clock.sleeps  # ilk backoff


@respx.mock
async def test_respects_retry_after(http: HttpClient, fake_clock):
    respx.get(f"{BASE}/robots.txt").respond(404)
    respx.get(f"{BASE}/a").mock(
        side_effect=[httpx.Response(429, headers={"Retry-After": "7"}), httpx.Response(200)]
    )
    await http.get(f"{BASE}/a")
    assert 7.0 in fake_clock.sleeps


@respx.mock
async def test_gives_up_after_max_attempts(http: HttpClient):
    respx.get(f"{BASE}/robots.txt").respond(404)
    route = respx.get(f"{BASE}/a").respond(503)
    with pytest.raises(HttpStatusError) as exc:
        await http.get(f"{BASE}/a")
    assert exc.value.status_code == 503
    assert route.call_count == 3


@respx.mock
async def test_404_is_not_retried(http: HttpClient):
    respx.get(f"{BASE}/robots.txt").respond(404)
    route = respx.get(f"{BASE}/a").respond(404)
    with pytest.raises(HttpStatusError):
        await http.get(f"{BASE}/a")
    assert route.call_count == 1


@respx.mock
async def test_network_error_raises_http_error(http: HttpClient):
    respx.get(f"{BASE}/robots.txt").respond(404)
    route = respx.get(f"{BASE}/a").mock(side_effect=httpx.ConnectError("boom"))
    with pytest.raises(HttpError):
        await http.get(f"{BASE}/a")
    assert route.call_count == 3


@respx.mock
async def test_throttles_same_host(http: HttpClient, fake_clock):
    respx.get(f"{BASE}/robots.txt").respond(404)
    respx.get(f"{BASE}/a").respond(200)
    respx.get("https://other.example/b").respond(200)
    await http.get(f"{BASE}/a", check_robots=False)
    await http.get(f"{BASE}/a", check_robots=False)
    assert fake_clock.sleeps == [2.0]
    # farklı site beklemez
    await http.get("https://other.example/b", check_robots=False)
    assert fake_clock.sleeps == [2.0]


@respx.mock
async def test_sends_user_agent():
    route = respx.get(f"{BASE}/a").respond(200)
    async with HttpClient(HttpSettings(user_agent="TestBot/1", respect_robots=False)) as client:
        await client.get(f"{BASE}/a")
    assert route.calls.last.request.headers["User-Agent"] == "TestBot/1"
