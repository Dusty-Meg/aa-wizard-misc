"""App Tasks"""

# Standard Library
import json
import logging

# Third Party
import requests
from celery import shared_task

# Django
from django.conf import settings

# Alliance Auth
from allianceauth.authentication.models import UserProfile
from allianceauth.eveonline.models import (
    EveCharacter,
)

from .app_settings import HR_FORUM_WEBHOOK, JABBERBOT_URL
from .models import Settings

logger = logging.getLogger(__name__)

# Create your tasks here


def send_discord_message(body_dict, webhook):
    header = {"Content-Type": "application/json"}

    requests.post(url=webhook, data=json.dumps(body_dict), headers=header)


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

    last_id_id = int(last_id.value)

    for aa_user in UserProfile.objects.filter(id__gt=last_id_id):
        try:
            logger.debug(
                f"Creating Discord thread for new user: {aa_user.user.username}"
            )

            thread_body = {
                "thread_name": aa_user.user.username,
                "content": f"AA Link: {settings.SITE_URL}/audit/r/{aa_user.main_character.character_id}/account/status",
            }

            send_discord_message(thread_body, HR_FORUM_WEBHOOK)

            last_id_id = aa_user.id
        except Exception as error:
            logger.error(f"Error connecting to discord! {error}")

    last_id.value = last_id_id

    last_id.save()
