"""
Blacklist check test
"""

# Standard Library
from unittest import mock

# Third Party
import requests

# Django
from django.test import TestCase

# Alliance Auth
from allianceauth.eveonline.models import EveCharacter

from .. import models as local_models
from .. import tasks as local_tasks

BASE_URL = "http://192.168.234.233:5000/blacklist"


def response(status_code):
    resp = requests.Response()
    resp.status_code = status_code
    return resp


class TestBlacklistCheck(TestCase):
    """
    TestBlacklistCheck
    """

    def setUp(self):
        local_models.Settings.objects.create(setting_id="BlacklistLastId", value="0")
        self.characters = [
            EveCharacter.objects.create(
                character_name=f"Alt {n}",
                character_id=n,
                corporation_name="Test Corp 1",
                corporation_id=2,
                corporation_ticker="TST2",
            )
            for n in (1, 2, 3)
        ]
        self.set_last_id(self.characters[0].id)

    def set_last_id(self, value):
        local_models.Settings.objects.filter(setting_id="BlacklistLastId").update(
            value=str(value)
        )

    def last_id(self):
        return int(
            local_models.Settings.objects.get(setting_id="BlacklistLastId").value
        )

    def requested_urls(self, mock_get):
        return [c.args[0] for c in mock_get.call_args_list]

    @mock.patch("requests.get", return_value=response(200))
    def test_checks_new_characters_only(self, mock_get):
        local_tasks.blacklist_check()

        self.assertEqual(
            [f"{BASE_URL}/Alt 2/", f"{BASE_URL}/Alt 3/"], self.requested_urls(mock_get)
        )
        self.assertEqual(
            local_tasks.JABBERBOT_TIMEOUT, mock_get.call_args.kwargs["timeout"]
        )
        self.assertEqual(self.characters[2].id, self.last_id())

    @mock.patch(
        "requests.get",
        side_effect=requests.exceptions.ConnectionError(
            "('Connection aborted.', RemoteDisconnected('Remote end closed connection'))"
        ),
    )
    def test_connection_aborted_counts_as_success(self, mock_get):
        local_tasks.blacklist_check()

        self.assertEqual(self.characters[2].id, self.last_id())

    @mock.patch(
        "requests.get",
        side_effect=[requests.exceptions.ReadTimeout("timed out"), response(200)],
    )
    def test_failure_stops_without_skipping(self, mock_get):
        local_tasks.blacklist_check()

        self.assertEqual([f"{BASE_URL}/Alt 2/"], self.requested_urls(mock_get))
        self.assertEqual(self.characters[0].id, self.last_id())

    @mock.patch("requests.get", side_effect=[response(200), response(504)])
    def test_http_error_keeps_earlier_progress(self, mock_get):
        local_tasks.blacklist_check()

        self.assertEqual(self.characters[1].id, self.last_id())

    @mock.patch(
        "requests.get",
        side_effect=requests.exceptions.ConnectionError("Connection refused"),
    )
    def test_connection_refused_is_failure(self, mock_get):
        local_tasks.blacklist_check()

        self.assertEqual(1, mock_get.call_count)
        self.assertEqual(self.characters[0].id, self.last_id())
