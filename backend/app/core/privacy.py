CONSENT_VERSION = "2026-11-v1"


def privacy_notice(wedding) -> dict:
    until = wedding.expires_at.strftime("%d %B %Y") if wedding.expires_at else "the date the photographer sets"
    return {
        "version": CONSENT_VERSION,
        "title": "Before we look for your photos",
        "points": [
            "You will take or choose a selfie. We use it only to find photos from this wedding that show you.",
            "Your selfie is checked in memory and discarded as soon as the search finishes. It is never saved.",
            f"To make searching possible, a numerical face template was created for each face in the wedding photos. "
            f"These stay on the photographer's system and are deleted by {until}, or earlier if the photographer removes them.",
            "Results are possible matches, not proof of who someone is. Some may be wrong and some photos of you may be missed.",
            "You only see photos that match your selfie. You cannot browse other guests' photos.",
            "We do not guess your age, gender, ethnicity or anything else about you.",
            "You can say no. Without a selfie, ask the photographer for your photos directly.",
            "To ask for photos of you to be removed, or for face data to be deleted, use the request form after your search.",
        ],
    }
