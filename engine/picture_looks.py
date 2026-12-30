"""What the machines look like that the image model has never seen.

Dec 28 2026. It knows a Model Y, a Semi, a Supercharger, a Falcon 9 and a
Dragon. A Cybercab, which one in seven of December's Tesla pictures names,
came out as a grey, a black and a gold four-door saloon inside one Short; a
Powerwall as a black television; Optimus as a chrome skeleton; a Starlink
terminal as a round dish on a mast and, told only that it is rectangular, as a
billboard in a field. So a picture that names one of these is asked for with a
sentence on how it looks.

One table for the whole network: what a machine looks like is a fact, not a
show's taste. Each sentence says what is THERE and never what is missing,
because a thing named as absent is painted (``engine.scene_briefs``). Look the
machine up before adding one, and look at the pictures after.

The sentence goes to the image model alone. The stored prompt stays the scene's
own words: the chapter matcher, the gallery search, the front page and the
retention report all read that as words about the story.

Pure text, no model call, never raises.
"""

from __future__ import annotations

import re

_CABIN = r"(?:interiors?|cabins?|dashboards?|seats?)"
#: Inside the car, not inside a factory that builds it.
_IN_THE_CABIN = re.compile(
    rf"\b(?:{_CABIN} (?:\w+ ){{0,4}}|inside (?:\w+ ){{0,3}})Cybercabs?\b"
    rf"|\bCybercabs?(?:['’]s)? (?:\w+ )?{_CABIN}\b", re.I)

#: A name in a scene, and what the image model is told about it.
LOOKS = (
    # The production car: https://teslanorth.com/2026/04/24/glossy-gold-tesla-cybercab-production-units-spotted-at-giga-texas/
    # Its shape and its cabin: https://builtin.com/articles/tesla-cybercab
    (re.compile(r"\bCybercabs?\b", re.I),
     "A Cybercab is a small, low two-seat coupe in glossy gold, with one long door on each "
     "side, a roof that slopes down to a short tail, big flat discs covering its wheels and "
     "one thin light bar across its nose"),
    # 1105 x 609 x 193 mm behind a glass cover:
    # https://energylibrary.tesla.com/docs/Public/EnergyStorage/Powerwall/3/InstallManual/BackupSwitch/en-us/GUID-EC527BC7-4750-4425-BBC4-DB8C000339B3.html
    (re.compile(r"\bPowerwalls?\b", re.I),
     "A Powerwall is a slim, plain white cabinet with a smooth front, about waist-high, "
     "fixed upright against a wall"),
    (re.compile(r"\bMegapacks?\b", re.I),
     "A Megapack is a white steel cabinet the size of a shipping container, with a row of "
     "tall doors along its side"),
    # The robot, not "Optimus gears" or "the Optimus line".
    (re.compile(r"\bOptimus(?: humanoid)?(?: robots?)?\b"
                r"(?! (?:\w+ )?(?:gears?|parts?|actuators?|components?|motors?|lines?|hands?"
                r"|factory|plant|production))", re.I),
     "An Optimus is a slim robot the height of a person, with smooth closed panels over its "
     "body and limbs and a plain glossy black face"),
    # 23.4 x 15.1 inches on a kickstand: https://www.slashgear.com/1760912/every-starlink-dish-explained/
    (re.compile(r"\bStarlink(?: \w+)? (?:terminal|antenna|receiver)s?\b", re.I),
     "A Starlink terminal is a thin, flat white rectangle the size of a large tray, set low "
     "and tilted up at the sky"),
    # NASA's Moon rocket, whole or in part. A 212 ft core stage and two 177 ft boosters:
    # https://www.nasa.gov/reference/space-launch-system/ (orange by its insulation:
    # https://www.planetary.org/articles/20151022-sls-now-orange). On Dec 29 2026 "core
    # stage and boosters" came out as two Space Shuttles and an Ariane in one Short.
    (re.compile(r"\bSLS (?=short[- ]stack\b|core stage\b.*\bboosters?\b)", re.I | re.S),
     "The SLS short stack is one tall, straight orange cylinder with a flat top, and a slimmer "
     "white booster almost as tall strapped upright to each side of it"),
    (re.compile(r"\bSLS core stage\b(?!.*\bboosters?\b)", re.I | re.S),
     "The SLS core stage is one long, straight orange cylinder with four engine bells at its foot"),
    (re.compile(r"\b(?:SLS|Space Launch System)\b(?! (?:short[- ]stack|core stage)\b)", re.I),
     "The SLS is a tall orange rocket with a slimmer white booster strapped to each side and a "
     "white spacecraft under a thin spire on top"),
)
_INSIDE_A_CYBERCAB = (
    "The cabin of a Cybercab has two wide seats side by side, facing a bare, low dashboard "
    "with one large screen in its middle")
#: Words the image model takes for something else, and the ones it knows. A dish
#: is drawn round, whatever is said about it afterwards. SpaceX's "Ship" came out
#: as a space shuttle, and "Booster 24" on its own as a rocket with wings.
_KNOWN_AS = (
    (re.compile(r"\bStarlink(?: satellite)? dish\b", re.I), "Starlink terminal"),
    (re.compile(r"\bStarlink(?: satellite)? dishes\b", re.I), "Starlink terminals"),
    (re.compile(r"\b(?:Starship )?Ship \d+(?: (?:upper )?stage)?\b"), "Starship upper stage"),
    (re.compile(r"\b([a-z]+,? )Ship(?: (?:upper )?stage)?\b(?! [A-Z])"), r"\1Starship upper stage"),
    (re.compile(r"\b(?:Super Heavy )?Booster \d{1,2}\b"), "Super Heavy booster"),
    (re.compile(r"\b(?:Artemis(?: (?:I{1,3}|IV|V|\d))?|NASA(?:['’]s)?) (?:moon |mega)?rocket\b", re.I),
     "SLS rocket"),
)
#: "Short stack" and "core stage" are said of NASA's Moon rocket, unless the
#: scene names another one that has a core stage.
_ITS_PARTS = re.compile(r"(?<!SLS )\b(short[- ]stack|core stage)\b", re.I)
_OTHER_ROCKETS = re.compile(
    r"\b(?:Falcon|Starship|Super Heavy|Ariane|Long March|Vulcan|Delta|Atlas|New Glenn|H3"
    r"|Soyuz|Proton|Angara|Electron|Neutron|Shuttle|Saturn|LVM3|GSLV|Vega|Antares|Zhuque)\b", re.I)


#: The first day whose pictures were drawn with these descriptions, and the first
#: one that knew NASA's Moon rocket.
_TOLD_SINCE = "2026-12-29"
_MOON_ROCKET_SINCE = "2026-12-30"


def drawn_as_it_looks(prompt: str, day: str) -> bool:
    """Whether a picture that was drawn from *prompt* on *day* shows its machines
    as they are. An older one of a Cybercab is a four-door saloon, so nobody
    shows it again (``engine/story_library.py``)."""
    told = with_looks(prompt)
    since = _MOON_ROCKET_SINCE if "The SLS " in told else _TOLD_SINCE
    return told == (prompt or "") or str(day or "")[:10] >= since


def with_looks(prompt: str) -> str:
    """*prompt*, and what each machine it names looks like. A prompt that names
    none is returned as it is."""
    prompt = prompt or ""
    for word, known in _KNOWN_AS:
        prompt = word.sub(known, prompt)
    if not _OTHER_ROCKETS.search(prompt):
        prompt = _ITS_PARTS.sub(r"SLS \1", prompt)
    said = [look for name, look in LOOKS if name.search(prompt)]
    if not said:
        return prompt
    if said[0].startswith("A Cybercab") and _IN_THE_CABIN.search(prompt):
        said[0] = _INSIDE_A_CYBERCAB
    return f"{prompt.rstrip(' .')}. {'. '.join(said)}."
