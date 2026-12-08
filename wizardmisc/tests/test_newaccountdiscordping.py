"""
New Account Discord Ping test
"""

# Standard Library
import json
from datetime import timedelta
from unittest import mock

# Django
from django.contrib.auth.models import User
from django.test import RequestFactory, TestCase
from django.utils import timezone

# Alliance Auth
from allianceauth.authentication.models import CharacterOwnership, UserProfile
from allianceauth.eveonline.models import EveCharacter
from allianceauth.tests.auth_utils import AuthUtils

from .. import models as local_models
from .. import tasks as local_tasks


def mocked_requests_post(*args, **kwargs):
    class MockResponse:
        def __init__(self, json_data, status_code):
            self.json_data = json_data
            self.status_code = status_code

        def json(self):
            return self.json_data

    if (
        kwargs["url"]
        == "https://discord.com/api/webhooks/44/HCdVva_OSpjEffffgYUnV6QgggLsAt-tTBSLPl3U4335rM3Rd9"
    ):
        return MockResponse({}, 200)

    return MockResponse(None, 404)


class TestExample(TestCase):
    """
    TestExample
    """

    @classmethod
    def setUpClass(cls):
        cls.factory = RequestFactory()
        UserProfile.objects.all().delete()
        EveCharacter.objects.all().delete()
        User.objects.all().delete()
        local_models.Settings.objects.all().delete()

        userids = range(1, 4)

        local_models.Settings.objects.create(
            setting_id="NewAccountDiscordPingLastId", value="1"
        )

        users = []
        characters = []
        for uid in userids:
            user = AuthUtils.create_user(f"User_{uid}")
            main_char = AuthUtils.add_main_character_2(
                user,
                f"Main {uid}",
                uid,
                corp_id=1,
                corp_name="Test Corp 1",
                corp_ticker="TST1",
            )
            CharacterOwnership.objects.create(
                user=user, character=main_char, owner_hash=f"main{uid}"
            )

            characters.append(main_char)
            users.append(user)

        super().setUpClass()

    @mock.patch("requests.post", side_effect=mocked_requests_post)
    def test_can_call_discord(self, mock_post):
        local_tasks.new_account_discord_ping()

        self.assertIn(
            mock.call(
                url="https://discord.com/api/webhooks/44/HCdVva_OSpjEffffgYUnV6QgggLsAt-tTBSLPl3U4335rM3Rd9",
                data='{"thread_name": "User_2", "content": "AA Link: https://example.com/audit/r/2/account/status"}',
                headers={"Content-Type": "application/json"},
                timeout=local_tasks.DISCORD_TIMEOUT,
            ),
            mock_post.call_args_list,
        )

        self.assertEqual(
            "3",
            local_models.Settings.objects.get(
                setting_id="NewAccountDiscordPingLastId"
            ).value,
        )


WEBHOOK = "https://discord.com/api/webhooks/44/HCdVva_OSpjEffffgYUnV6QgggLsAt-tTBSLPl3U4335rM3Rd9"


class TestNewAccountPingWithoutMain(TestCase):
    """Accounts without a main, and Discord failures, must not lose real sign-ups."""

    def setUp(self):
        start = (
            UserProfile.objects.order_by("-id").values_list("id", flat=True).first()
            or 0
        )
        local_models.Settings.objects.update_or_create(
            setting_id="NewAccountDiscordPingLastId", defaults={"value": str(start)}
        )

    def _user(self, name, with_main=True, joined_ago=timedelta(0)):
        user = AuthUtils.create_user(name)
        if with_main:
            AuthUtils.add_main_character_2(
                user,
                f"{name} Main",
                9000 + user.pk,
                corp_id=1,
                corp_name="C",
                corp_ticker="C",
            )
        User.objects.filter(pk=user.pk).update(date_joined=timezone.now() - joined_ago)
        return UserProfile.objects.get(user=user)

    def _last_id(self):
        return local_models.Settings.objects.get(
            setting_id="NewAccountDiscordPingLastId"
        ).value

    def _pinged(self, mock_post):
        return [
            json.loads(c.kwargs["data"])["thread_name"]
            for c in mock_post.call_args_list
        ]

    @mock.patch("requests.post", side_effect=mocked_requests_post)
    def test_old_account_without_main_is_skipped(self, mock_post):
        self._user("placeholder", with_main=False, joined_ago=timedelta(days=4))
        newest = self._user("real_pilot")

        local_tasks.new_account_discord_ping()

        self.assertEqual(self._pinged(mock_post), ["real_pilot"])
        self.assertEqual(self._last_id(), str(newest.id))

    @mock.patch("requests.post", side_effect=mocked_requests_post)
    def test_account_still_signing_up_is_retried_not_skipped(self, mock_post):
        before = self._last_id()
        signing_up = self._user("signing_up", with_main=False)
        self._user("after_it")

        local_tasks.new_account_discord_ping()

        self.assertEqual(self._pinged(mock_post), [])
        self.assertEqual(self._last_id(), before)

        # Next run, once AA has set the main, the account is pinged.
        AuthUtils.add_main_character_2(
            signing_up.user,
            "Signing Main",
            8999,
            corp_id=1,
            corp_name="C",
            corp_ticker="C",
        )
        local_tasks.new_account_discord_ping()

        self.assertEqual(self._pinged(mock_post), ["signing_up", "after_it"])

    @mock.patch("requests.post")
    def test_discord_failure_stops_and_retries_next_run(self, mock_post):
        before = self._last_id()
        self._user("first")
        self._user("second")
        mock_post.return_value = mock.Mock(status_code=429)

        local_tasks.new_account_discord_ping()

        self.assertEqual(mock_post.call_count, 1)
        self.assertEqual(self._last_id(), before)
