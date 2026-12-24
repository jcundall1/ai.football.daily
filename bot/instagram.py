"""Publish a carousel through Instagram's official API (Unified login)."""
import sys
import time

import requests

from . import config


class InstagramError(RuntimeError):
    pass


class Instagram:
    def __init__(self, token, base=None, poll_seconds=15, upload=None):
        self.upload = upload or config.UPLOAD_URL
        self.token, self.base, self.poll = token, base or config.GRAPH_URL, poll_seconds

    def call(self, method, path, **params):
        try:
            reply = requests.request(
                method, f"{self.base}/{path}", timeout=60,
                headers={"Authorization": f"Bearer {self.token}"},
                **({"params": params} if method == "GET" else {"data": params}),
            )
            body = reply.json()
        except (requests.RequestException, ValueError) as err:
            raise InstagramError(f"{path}: no valid reply ({type(err).__name__})") from None
        if not reply.ok or "error" in body:
            error = body.get("error", {})
            raise InstagramError(f"{path}: {error.get('message', reply.status_code)} (code {error.get('code')})")
        return body

    def wait(self, container):
        for _ in range(20):
            status = self.call("GET", container, fields="status_code")["status_code"]
            if status == "FINISHED":
                return
            if status in ("ERROR", "EXPIRED"):
                raise InstagramError(f"Instagram could not process the image (status {status})")
            time.sleep(self.poll)
        raise InstagramError("Instagram took too long to process the images")

    def account(self):
        """The Instagram account the token was issued for, as {"id", "username"}."""
        found = self.call("GET", "me/assigned_instagram_accounts", fields="id,username").get("data", [])
        wanted = config.INSTAGRAM_USERNAME.lstrip("@").lower()
        if wanted:
            found = [a for a in found if a["username"].lower() == wanted]
        if len(found) != 1:
            names = ", ".join(a["username"] for a in found) or "none"
            raise InstagramError(f"expected one Instagram account for this token, found: {names}. "
                                 "If there are several, set INSTAGRAM_USERNAME in bot/config.py")
        return found[0]

    def find_recent(self, user, caption):
        """The id of a recent post with this caption, so a re-run never posts twice."""
        for post in self.call("GET", f"{user}/media", fields="id,caption", limit=10).get("data", []):
            if (post.get("caption") or "").split("\n")[0] == caption.split("\n")[0]:
                return post["id"]
        return None

    def publish_reel(self, video, caption, cover):
        """Sends a video file straight to Instagram. `cover` is the moment used as its cover, in milliseconds."""
        user = self.account()["id"]
        existing = self.find_recent(user, caption)
        if existing:
            return existing
        reel = self.call("POST", f"{user}/media", media_type="REELS", upload_type="resumable", caption=caption,
                         share_to_feed="true", thumb_offset=cover)["id"]
        content = video.read_bytes()
        try:
            reply = requests.post(f"{self.upload}/{reel}", data=content, timeout=300, headers={
                "Authorization": f"OAuth {self.token}", "offset": "0", "file_size": str(len(content))})
        except requests.RequestException as err:
            raise InstagramError(f"video upload: no valid reply ({type(err).__name__})") from None
        if not reply.ok:
            raise InstagramError(f"video upload was refused ({reply.status_code}): {reply.text[:300]}")
        self.wait(reel)
        return self.call("POST", f"{user}/media_publish", creation_id=reel)["id"]

    def publish(self, image_urls, caption, ai=True):
        user = self.account()["id"]
        existing = self.find_recent(user, caption)
        if existing:
            return existing
        children = [self.call("POST", f"{user}/media", image_url=url, is_carousel_item="true")["id"]
                    for url in image_urls]
        for child in children:
            self.wait(child)
        carousel = dict(media_type="CAROUSEL", children=",".join(children), caption=caption)
        label = {"is_ai_generated": "true"} if ai else {}
        try:
            # The AI label is set on the carousel; Instagram rejects it on single slides
            parent = self.call("POST", f"{user}/media", **carousel, **label)["id"]
        except InstagramError as err:
            # Meta's docs don't say whether Unified login accepts the label. The caption discloses AI use anyway.
            if "is_ai_generated" not in str(err):
                raise
            print("warning: Instagram refused the AI label, so posting without it", file=sys.stderr)
            parent = self.call("POST", f"{user}/media", **carousel)["id"]
        self.wait(parent)
        return self.call("POST", f"{user}/media_publish", creation_id=parent)["id"]

