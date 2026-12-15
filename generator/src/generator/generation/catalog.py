"""Справочник персонажей и шаблоны игровых серверов."""

from dataclasses import dataclass
from random import Random

from generator.models import Player

CLASSES = ("Warrior", "Mage", "Priest", "Rogue", "Paladin")
FACTIONS = ("Alliance", "Horde")
_LEGACY_GUILDS = ("Aurora", "Tempest", "Ember", "Nova")
_LEGACY_REALMS = ("Gordunni", "Warsong", "Silvermoon")


@dataclass(frozen=True, slots=True)
class _RealmTemplate:
    """Число гильдий каждой фракции задаёт относительную населённость сервера."""

    name: str
    alliance_guilds: int
    horde_guilds: int


_TEMPLATES = (
    _RealmTemplate("Gordunni", 16, 8),
    _RealmTemplate("Warsong", 8, 14),
    _RealmTemplate("Silvermoon", 12, 8),
    _RealmTemplate("Ravencrest", 9, 7),
    _RealmTemplate("Blackrock", 5, 9),
)


def _build_guilds() -> tuple[tuple[str, str, str], ...]:
    """Каждая новая гильдия принадлежит одному серверу и одной фракции."""
    guilds = []
    for realm in _TEMPLATES:
        for faction, count in zip(FACTIONS, (realm.alliance_guilds, realm.horde_guilds)):
            for number in range(1, count + 1):
                name = f"{realm.name} {faction} {number:02}"
                guilds.append((realm.name, faction, name))
    return tuple(guilds)


_GUILDS = _build_guilds()


class PlayerCatalog:
    """Создаёт стабильный справочник независимо от размера батча и seed событий."""

    def __init__(self, count: int) -> None:
        if count < 1:
            raise ValueError("Справочник должен содержать хотя бы одного персонажа")
        self.players = [self._player(i) for i in range(1, count + 1)]
        active = {p.server_realm for p in self.players}
        self.realms = tuple(t.name for t in _TEMPLATES if t.name in active)

    @staticmethod
    def _player(player_id: int) -> Player:
        nickname = f"Hero{player_id:03}"
        if player_id <= 120:
            # Сохраняем исходные строки dim_players и контрольные сценарии.
            return Player(player_id, nickname, CLASSES[player_id % 5], FACTIONS[player_id % 2],
                          _LEGACY_GUILDS[player_id % 4], _LEGACY_REALMS[player_id % 3])

        # При расширении каталога прежние ID сохраняют класс, сервер и гильдию.
        rng = Random(player_id)
        realm, faction, guild = rng.choice(_GUILDS)
        return Player(player_id, nickname, rng.choice(CLASSES), faction, guild, realm)
