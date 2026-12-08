"""App Tasks"""

# Standard Library
import json
import logging
from datetime import timedelta

# Third Party
import requests
from celery import shared_task

# Django
from django.conf import settings
from django.utils import timezone

# Alliance Auth
from allianceauth.authentication.models import UserProfile
from allianceauth.eveonline.models import (
    EveCharacter,
)

from .app_settings import HR_FORUM_WEBHOOK, JABBERBOT_URL
from .models import Settings

logger = logging.getLogger(__name__)

# Create your tasks here


# (connect, read) timeouts for Discord webhooks.
DISCORD_TIMEOUT = (10, 30)

# AA creates a profile a moment before setting its main during sign-up. A profile
# still without a main after this long is not a sign-up in progress (e.g. a
# placeholder account another app created), so the new account ping skips it.
NEW_ACCOUNT_NO_MAIN_GRACE = timedelta(hours=1)


class DiscordWebhookError(Exception):
    """Discord did not accept a webhook message."""


def send_discord_message(body_dict, webhook):
    header = {"Content-Type": "application/json"}

    response = requests.post(
        url=webhook,
        data=json.dumps(body_dict),
        headers=header,
        timeout=DISCORD_TIMEOUT,
    )
    if not 200 <= response.status_code < 300:
        raise DiscordWebhookError(
            f"Discord webhook returned HTTP {response.status_code}"
        )


def get_full_class_name(obj):
    module = obj.__class__.__module__
    if module is None or module == str.__class__.__module__:
        return obj.__class__.__name__
    return module + "." + obj.__class__.__name__


# (connect, read) timeouts for JabberBot. The read timeout must be longer than
# JabberBot's own relay timeout so it can answer with a 504 first.
JABBERBOT_TIMEOUT = (10, 180)


def check_blacklist(character) -> bool:
    """Ask JabberBot to blacklist-check one character. Returns True on success."""
    try:
        logger.debug(f"Checking character: {character.character_name}")
        response = requests.get(
            f"{JABBERBOT_URL}/blacklist/{character.character_name}/",
            timeout=JABBERBOT_TIMEOUT,
        )
        response.raise_for_status()
    except requests.exceptions.ConnectionError as error:
        # Older JabberBot versions drop the connection once the check is done
        # instead of sending a response, so this means success.
        if "Connection aborted" in str(error):
            return True
        logger.error(
            f"Error connecting to Jabber! {error} : {type(error).__name__} : {get_full_class_name(error)}"
        )
        return False
    except Exception as error:
        logger.error(
            f"Error connecting to Jabber! {error} : {type(error).__name__} : {get_full_class_name(error)}"
        )
        return False

    return True


@shared_task
def blacklist_check():
    settings_key = "BlacklistLastId"
    last_id, created = Settings.objects.get_or_create(
        setting_id=settings_key,
        defaults={"setting_id": settings_key, "value": "0"},
    )

    for character in EveCharacter.objects.filter(id__gt=int(last_id.value)).order_by(
        "id"
    ):
        if not check_blacklist(character):
            # Stop here so this character is retried next run instead of being
            # skipped when a later one succeeds, and so a broken relay doesn't
            # tie up a worker timing out on every remaining character.
            break

        # Save after each success so progress survives the task being killed.
        last_id.value = str(character.id)
        last_id.save(update_fields=["value"])


@shared_task
def new_account_discord_ping():
    settings_key = "NewAccountDiscordPingLastId"
    last_id, created = Settings.objects.get_or_create(
        setting_id=settings_key,
        defaults={"setting_id": settings_key, "value": "1"},
    )
    still_signing_up = timezone.now() - NEW_ACCOUNT_NO_MAIN_GRACE

    for aa_user in (
        UserProfile.objects.filter(id__gt=int(last_id.value))
        .select_related("user", "main_character")
        .order_by("id")
    ):
        username = aa_user.user.username

        if aa_user.main_character is None:
            if aa_user.user.date_joined > still_signing_up:
                # Probably mid sign-up: stop here and retry this account next run.
                logger.debug(
                    f"New account {username} has no main yet, retrying next run"
                )
                break
            logger.info(
                f"Skipping new account ping for {username}: account has no main character"
            )
        else:
            logger.debug(f"Creating Discord thread for new user: {username}")
            thread_body = {
                "thread_name": username,
                "content": f"AA Link: {settings.SITE_URL}/audit/r/{aa_user.main_character.character_id}/account/status",
            }
            try:
                send_discord_message(thread_body, HR_FORUM_WEBHOOK)
            except Exception as error:
                # Stop so this account is retried next run rather than skipped.
                logger.error(
                    f"Error sending new account ping to Discord for {username}: {error}"
                )
                break

        # Save after each account so progress survives the task being killed.
        last_id.value = str(aa_user.id)
        last_id.save(update_fields=["value"])
