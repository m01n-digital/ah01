"""Installing the handbook as a skill and registering the hook with the three agent CLIs.

Both steps are optional: the cards point to the handbook inside the package, and without a registered
hook the launcher puts the role card in front of the first prompt. Installing adds what the launcher
cannot do: context warnings, the handover instruction, and the session binding that --park reads.

Where things go
    skill   claude: <claude dir>/skills/ah01/   codex: <codex home>/skills/ah01/
            agy:    ~/.gemini/config/skills/ah01/
    hooks   claude: <claude dir>/settings.json  (SessionStart, UserPromptSubmit, statusLine)
            codex:  <codex home>/hooks.json     (UserPromptSubmit)
            agy:    ~/.gemini/config/hooks.json (PreInvocation)

<claude dir> is $CLAUDE_CONFIG_DIR or ~/.claude, <codex home> is $CODEX_HOME or ~/.codex.
A skill file that is already there is compared and kept byte for byte, whatever its encoding, and it
is never replaced when it cannot be read or its copy cannot be written. Which skill folders this
installer wrote to is noted in <state dir>/installed-skills.json: `--uninstall-skill` only looks
there, and only takes files that still are the packaged handbook.
A config file is never rewritten when it cannot be parsed, and the first change keeps a copy next to
it (<file>.bak-ah01, readable by the owner only; a copy that an older version left more open is closed
on the next run, its content stays). A rewritten file keeps its permission bits, and of the hooks in
it only ah01's own command is ever replaced or removed: a command counts as ah01's own only when the
program it runs is ah01 in one of the forms this installer writes, never because the text shows up
among the arguments of another program.
"""
import errno
import hashlib
import json
import ntpath
import os
import re
import shlex
import shutil
import stat
import sys

from . import _platform, agents, cards, runs
from .i18n import t

SKILL_NAME = "ah01"
INSTALLED_FILES = ("SKILL.md", "DESIGN_AND_CONTENT.md", "REVIEW_PROFILES.md", "SYSTEM_AND_OPS.md")
# SHA-256 digests of unmodified previous packaged skill files (cf11691, 1113b14, 33a950c, 750e5c3, 1f52652, 04c2689,
# a659868, 9901a72, 51f2d3f, 0b7c028, ba956a1, 4bf74e5, eea4dd3, 1a35968, 9bf06be, cd2b928, e3d2ef8, 378014b,
# 55c763d, 174c75d, 1d59827, f93b2a4, b886d9e, ecb9b3d, 6ad32d1, a9ce483, eb6d8d9;
# EN & DE), so upgrades preserve existing user backups and --uninstall-skill removes clean legacy installs.
_PREVIOUS_PACKAGED_SHA256 = {
    "SKILL.md": frozenset({
        "c67cadf3a1293a6f3b40a58d6c71500f26e087d408574a064a99d11abd273e55",  # cf11691 EN
        "3f27f7e801ebf21febc13d2891ba4d794da11d63b42e4c5410118d77c7eea92e",  # cf11691 DE
        "0bd6453e26bf934cc3288dcde1840f96bd660b36f87065ad8b228261363021e2",  # 1113b14 EN
        "1b44ba5f3acba2474851cee171515413b310bcb52cf10bd123ad614189b6c113",  # 1113b14 DE
        "026bcb9468e29c577cd29fa58825fea552db4f1f5eee9b4267818feb6f174295",  # 1f52652 EN
        "c9bb0752121a5e51b4f2f5193de25deb63f4fa007c300ad1cedd5deaa3681a07",  # 1f52652 DE
        "59f57428b006415e8ddd38c2b57fb230e493d1d63c31d64d28a931d2d8c143dc",  # 04c2689 EN
        "0617c8d8a943ad74ff2c8e204ac0ca07c0659ed4e79383007ff5eeb57d8a98e9",  # 04c2689 DE
        "cfe68d96b28c1a4faaa271187e1e33e1d4ba78f070684827bcb61096ca160cda",  # 6e91ffb EN (v0.2.1-v0.2.7)
        "6222dbfd7ee9e2345dc28025137c0fac011dfdc617133cabcaddbbe30655736d",  # 6e91ffb DE (v0.2.1-v0.2.7)
        "d2fec07b85d3a07c48a41bfffe681f13fa83e45b242520bca3a5e8f153f1cc7d",  # 378014b EN (v0.2.8-v0.2.11)
        "fe1121092fe00833e9252bac6c8c757a0c129bd897eedb5abde3a64eedba45f5",  # 378014b DE (v0.2.8-v0.2.11)
        "186dcae99faf73ef2eb4cb7cf445625925c46e9e5954caa70e8311ec6e79d4ba",  # c059700 EN (v0.2.12)
        "0bd34e08f34bd5db7950fea53f0ac7065fd65bb3c563b1e194ea5b9a313b00fe",  # c059700 DE (v0.2.12)
        "654810270a4112d4c5dd602d592854d113e13b34da2b3a01e7fd597ddd76da36",  # 9bf06be EN (v0.2.13-v0.2.15)
        "4d5cbf27ebbd5abef44b77baa1ee6949926f417c8767105589a2a7d5e39a9bc0",  # 9bf06be DE (v0.2.13-v0.2.15)
        "14e58c1f1d1a15c33c9fc3716a31c0bf81389ab092014d0311f8477772b4e0d6",  # 174c75d EN (v0.2.16-v0.2.20)
        "7e37f2c2ce5cbdc2aa55914858878b792781f32b49d4fdc7cb0f667ff2273a6d",  # 174c75d DE (v0.2.16-v0.2.20)
        "bb49e282b800838146ce36d3850b0390380d21653aa0dc9ac917ca606b212b71",  # f93b2a4 EN (v0.3.0)
        "510b82951ec6d8847c55d923c48843dc6ced4ba9cc36982a72a48c61edb512b5",  # f93b2a4 DE (v0.3.0)
        "1ab008f046b7abba934b2757f63234e0fa89e81f1e08463e2debd742b5aa6d12",  # ecb9b3d EN (after v0.3.0)
        "678973af1b63fbe79f718ffe89d455813127c52ce42be84c821f93f529814788",  # ecb9b3d DE (after v0.3.0)
        "8f3713f3d793ea052b8b8870abad295068a09cc808040a027b1eabed51780512",  # e7f60d3 EN
        "3446591c4e158f8a5a992850d90481bb7eea81a0e19a1d59606b4ad4704677a0",  # e7f60d3 DE
        "9e8fe6c3713f4d5e78de4279eb28bb584a13dc9830231f8a52ceecc584387a8c",  # 6ad32d1 EN (v0.4.0-v0.5.1)
        "8d04c46b06ee47cd1f1054f3afca57c0886de0aac493fac517954b44b1960591",  # 6ad32d1 DE (v0.4.0-v0.5.1)
        "23c3b25e1f52cc4fbb8f2ba73531bdacbc4a3c6443db603c7ac8ce6e57836438",  # eb6d8d9 EN (v0.5.2)
        "ce6ffc279c93f9eb9e419212202af9511cd6cb53244723d8123ecf2a4ca62db4",  # eb6d8d9 DE (v0.5.2)
    }),
    "DESIGN_AND_CONTENT.md": frozenset({
        "ee75ae8fc9dbf7221ef292477c92809beacd714e39f6d8152faa421bd65a95d5",  # 1f52652 EN
        "c94e0a61edfe5056c086ead7dde8ddceda0ade900071a369a0e36af407dbc69e",  # 1f52652 DE
        "7ab2759efe0cae9533ac2a0250b2d1a4d69d63390f4c3a17a925af1a2996db55",  # a659868 EN
        "608f4f6f26f90f5ce9f5c25d64bc4b28a7a8ccf6e360853d8e4618ec80cb373d",  # a659868 DE
        "88d6d43c2350bda85fde2d0f70295bb7c2a7552dc02b0554ec4be8220d747c56",  # ba956a1 EN (v0.2.1)
        "86df41e6b71679d610cb6d5970175b9dfe6a91fd7703268e911009de07849ec2",  # ba956a1 DE (v0.2.1)
        "8eb60ca1a7c19166699ec5997b9b902cda80da88b6241807bef7ecd3a30597e9",  # 4bf74e5 EN (v0.2.2-v0.2.9)
        "465900fd6ac1ec03c5359cd46d2c259b2306ebb9decb64ee0fbee6e0dfb2e997",  # 4bf74e5 DE (v0.2.2-v0.2.9)
        "3576af37622874ad0b082b8452808726f576853cb3719718a2199291e9aa6a0d",  # 1a35968 EN (v0.2.10-v0.2.13)
        "87ed29c0cfea2caf7ea768c4344efc2273b1877746ee06a25588ce4143abfc4b",  # 1a35968 DE (v0.2.10-v0.2.13)
        "f673d3cab29f03c8c03afdb54580582bc7df8e9328e2ecaf06d6d1c25423046a",  # cd2b928 EN (v0.2.14-v0.2.15)
        "4b8f0df8880b9f24035a328c7a9ad47c7818f3a81da8301a7bb1268c5580077e",  # cd2b928 DE (v0.2.14-v0.2.15)
        "5bd31a032d9630689eebede683e7c04d02d02b6e6b9c9d4b8fa02b1d05cc5e9c",  # 55c763d EN (v0.2.16)
        "6ffc807b5d3a2ea646197ddd15ba70e250cbd64422baae42b52512065e768231",  # 55c763d DE (v0.2.16)
        "0ad56cfcdb8450fe14efec37810705b0c1fd2ce8ddb7450f21a4e8d33e863639",  # 1d59827 EN (v0.2.17-v0.2.20)
        "4fbb835184c7ab1b9ab0682fc35c80c9a042651be7f6905500e26aa6c8cd24e2",  # 1d59827 DE (v0.2.17-v0.2.20)
        "419f03e95a592be7705fe7bb397f0c393ab9af2e82f903d910692f49af7e6471",  # eb6d8d9 EN (v0.3.0-v0.5.2)
        "0f3f0b0fdc16fc51cecedab1ed76012d3e661497119feb1016819909a6911b07",  # eb6d8d9 DE (v0.3.0-v0.5.2)
    }),
    "REVIEW_PROFILES.md": frozenset({
        "d5f1f6a92b028f1d29b4bdd083d5bb3677e1d422e6436370f52248e4610e47a7",  # cf11691 EN
        "d877ba0d7e50a4f2a02ae59cc4bb7422f9915350e39ec6f2dcc52e5a9c5e72f7",  # cf11691 DE
        "ead4ea9cc6f19f894e8df7cb68837206085f2df09ded4aa2edd05dcba18e8caa",  # 1113b14 EN
        "f6d91843226f9b26aab387b3510608b4c909fb4a8b95959cd256db2026249329",  # 1113b14 DE
        "bc861182317c83c6b5bc0c37b5de7ce2864fee98e170ada138cc1fa379604da0",  # 33a950c EN
        "98ccc21ef758e6682259434509ca4d88732a585fab5cca1344a4a63afc07af13",  # 33a950c DE
        "7d588b93a72e243ac761c0987464178729617c046dbc8310e963d6b620b81c7d",  # 750e5c3 EN
        "76c5a2634ceab712cc955d7d17c63f8c024a1bfb8eb51eab7fad0e3c89a605ec",  # 750e5c3 DE
        "125260fc53a4ddfe244cda3b19e181630cc9e1daaef5dd30bfbd854a0b8f55a4",  # a659868 EN
        "b58ecfe946c0b1daf0008cd0326d22615f7c60c3c6206d09790812ad87151bc1",  # a659868 DE
        "f6ef9ff82c818711ee811a38f438df2f2b9c1b41a49e4f685d13a1621138a036",  # 9901a72 EN
        "df4d091f576474c55b01926215256c8e2f39b8e622a59499fc8d1bf8d80a8f86",  # 9901a72 DE
        "e0f12f8af75747d6077ce7256bfe45f5bb788de79df40e7d5770bc60a1fa84db",  # 51f2d3f EN
        "27335f091dee7059bfb615bafa453f9d680f4e2f8560d3c30612ce02a7400f10",  # 51f2d3f DE
        "e652081c20b73e5a2cccf006ef59002d954c2032c1bcb22a29ca860298e915f9",  # 0b7c028 EN (v0.2.0)
        "09f9c9a4ff92688cac386d9f0f373bbdfbaa140f9f974fa181d69904950f0b84",  # 0b7c028 DE (v0.2.0)
        "9fc11f3b9fd07fa8aa797da7a7f96a5e421de83629335ee86f5503de47e3b7c2",  # ba956a1 EN (v0.2.1)
        "163f0a81806e1bcb514d4c0e9c3cb07ad4a474a6600a198b071ab4bb469a665c",  # ba956a1 DE (v0.2.1)
        "354c26ee77f1fc48ec44cfd9dc1a1ac5f1ec54a45204554257d3132eeb8d2776",  # 4bf74e5 EN (v0.2.2-v0.2.5)
        "b2b7cfe49ac0a7f1e0da2f40857895f8224a7f73cbdc1ab700d2514f780bb2da",  # 4bf74e5 DE (v0.2.2-v0.2.5)
        "14804b3bc9b58f207bc2b2916db3cd78837af5cb064d4271d952f40f0d1f49bc",  # eea4dd3 EN (v0.2.6)
        "5a700ba37e4d6a2552b838aef4e969da3faf63793aa0bab52fc9b2b649147f00",  # eea4dd3 DE (v0.2.6)
        "8e410128824841fe990d03467821f5811506b89446526b499012fa816db331b7",  # ed2e495 EN (v0.2.7-v0.2.9)
        "6276aca9f8c1592094d5f8b9715c0eac7672c3f493860b6bdaa89b9d55b12776",  # ed2e495 DE (v0.2.7-v0.2.9)
        "351180aaf20b5baa4bf78a9597720b5010802a2ce5c10fab017830ffe3136012",  # 1a35968 EN (v0.2.10-v0.2.13)
        "3b8b11dc4f01d1ffc04046b38cced7c7238ae8f58a4e7e5778c4a6a26001e4b2",  # 1a35968 DE (v0.2.10-v0.2.13)
        "2cae3c5b3f40e9dab683a06e1597f7156c59e7ec1bb857589768f845b864030b",  # e3d2ef8 EN (v0.2.14-v0.2.15)
        "cf5ce8800f466fae5fe8833ae504436d69d3c89217d8bdbe90b077559e289fb7",  # e3d2ef8 DE (v0.2.14-v0.2.15)
        "05bba6f6ca7638cf83fac8b61e5c6382697c0c7d9b26ea37ba8afba1d69c7ec0",  # 55c763d EN (v0.2.16)
        "8e327f5fac5c8062b447b7eac15f51509e0426bf75eb74cdd5cc0d87cca4fdaa",  # 55c763d DE (v0.2.16)
        "7dc60eea7b1f36cbbd4cf92d60b62290bda127d1c145223aaa7cdbf1a5322442",  # 1d59827 EN (v0.2.17-v0.2.20)
        "b40d8a0a9d425976d2c8bb9352222a5975c29b2f6a175c97146e41388c56041b",  # 1d59827 DE (v0.2.17-v0.2.20)
        "e8ee72e5204e8fb2ad1e3e9476271b9a75fce63a8b01fd7a47538b4b9cb6052c",  # b886d9e EN (v0.3.0 to ecb9b3d)
        "bdf88841b53e817ea6c4e54737bed45c4f62341dd65402f4316f475ff2c40a1e",  # b886d9e DE (v0.3.0 to ecb9b3d)
        "a02ca6dc33ba7abd3ed84406a35b61bd19af3b4286f8507d23581b50ccf88daa",  # a000a60 EN
        "0348e416bd9509e6a5d0c574d83469d13d16877a5502cfc6142b3045fc2363ec",  # a000a60 DE
        "64afd3d05724678375c2ec67726b5d85a73ea41132841a2225b6e7fac6e0df1f",  # a9ce483 EN (v0.4.0-v0.5.1)
        "48ad5efc49914431131455c33b1168c5cd2417caa4008f57818e314376a94748",  # a9ce483 DE (v0.4.0-v0.5.1)
        "39cc86a3be531eb0b6ecd682742e90e3b05e6676df22269ca66807c1bc9601fa",  # eb6d8d9 EN (v0.5.2)
        "e115b022d90f5ed8f21a8bf7327ba558dd3f88e3df22346a5bd17b35af9b4186",  # eb6d8d9 DE (v0.5.2)
    }),
    "SYSTEM_AND_OPS.md": frozenset({
        "5f3e446e8b3b100f3509eae2aa746d03c09ca3195bc3244193a7d66575d971ea",  # 04c2689 EN
        "135f59ee6cf5fa9b07af52169bab7b99be0dcc5a97e466aa93330136c1f9cf99",  # 04c2689 DE
        "0f743f0f7a17e64d2c07edd46a26475114ee037a0221a67f864d7e4143a5bb15",  # 6e91ffb EN (v0.2.1-v0.2.7)
        "2bc19ab616d985a4ddfc7cd9d80810b8df55676dbb2b58a0ecc18f60f485b340",  # 6e91ffb DE (v0.2.1-v0.2.7)
        "1b0fdfe6892b36943ecf5f56b9ba3057e948ab82e1a1166424ca58eb7de52bd3",  # 378014b EN (v0.2.8-v0.2.15)
        "030aab6da17f66438279f605baba14b4a285ce73b0e9731eebe0a001143fe1ee",  # 378014b DE (v0.2.8-v0.2.15)
    }),
}
RECEIPT_NAME = "installed-skills.json"   # in the state directory: the skill folders --install-skill wrote to
RECEIPT_VERSION = 1
HOOK_TIMEOUT_S = 5
PYTHON_NAME = re.compile(r"(?:python|pypy)[0-9.]*\Z")
AGY_HOOK_KEY = "ah01"
BACKUP_MODE = 0o600
SKILL_BACKUP_LIMIT = 99            # <name>.bak, then <name>.bak.1 ... <name>.bak.99
# What each client needs in its own config to work without approval prompts. ah01 only reads these.
AUTONOMOUS_SETTINGS = {
    "claude": (("permissions.defaultMode", "bypassPermissions"), ("skipDangerousModePermissionPrompt", True)),
    "codex": (("approval_policy", "never"), ("sandbox_mode", "danger-full-access")),
    "agy": (("toolPermission", "always-proceed"),),
}
# Recommended entries for permissions.deny: commands that would end the Rex server for every session.
GUARD_RULES = {
    "claude": ("Bash(rex server stop*)", "Bash(rex server restart*)", "Bash(ah01 --park*)"),
    "agy": ("command(rex server stop)", "command(rex server restart)", "command(ah01 --park)"),
}
# Bash(...) rules do not cover Claude Code's PowerShell tool. On native Windows it needs its own.
POWERSHELL_GUARD_RULES = tuple(rule.replace("Bash(", "PowerShell(", 1) for rule in GUARD_RULES["claude"])
# A multi-line string (1), a string on one line (2) or a comment, whichever starts first.
TOML_TOKEN = re.compile(r'''("""(?:\\[\s\S]|[^\\])*?(?:"{3,5}|\Z)|\'{3}[\s\S]*?(?:\'{3,5}|\Z))'''
                        r'''|("(?:\\.|[^"\\\n])*"|\'[^\'\n]*\')|\#[^\n]*''')


def _home(env):
    return _platform.user_home(env)


def claude_dir(env=None):
    env = os.environ if env is None else env
    return env.get("CLAUDE_CONFIG_DIR") or os.path.join(_home(env), ".claude")


def codex_home(env=None):
    env = os.environ if env is None else env
    return env.get("CODEX_HOME") or os.path.join(_home(env), ".codex")


def agy_config_dir(env=None):
    env = os.environ if env is None else env
    return os.path.join(_home(env), ".gemini", "config")


def agy_settings_file(env=None):
    env = os.environ if env is None else env
    return os.path.join(_home(env), ".gemini", "antigravity-cli", "settings.json")


def _program_name(path):
    name = ntpath.basename(path)
    return _platform.strip_exe(name).lower() if name.lower().endswith((".exe", ".cmd", ".bat")) else name


def launcher_command():
    """The command a client config should call: this ah01, by absolute path."""
    def quote(path):
        return f'"{path}"' if _platform.IS_WINDOWS else shlex.quote(path)

    own = os.path.abspath(sys.argv[0]) if sys.argv and sys.argv[0] else ""
    if _program_name(own) == "ah01" and os.path.isfile(own):
        return quote(own)
    explicit = os.environ.get("AH01_EXECUTABLE")
    if explicit and os.path.isfile(explicit):
        return quote(explicit)
    name = "ah01.exe" if _platform.IS_WINDOWS else "ah01"
    sibling = os.path.join(os.path.dirname(os.path.abspath(sys.executable or "")), name)
    if os.path.isfile(sibling):
        return quote(sibling)
    found = shutil.which("ah01")
    if found:
        return quote(found)
    return f"{quote(sys.executable)} -m ah01"


def _command_words(command):
    """Recognize the literal PowerShell and cmd launcher forms even when reading them on POSIX."""
    if not isinstance(command, str):
        return []
    command = command.strip()
    if command.startswith("&"):
        match = re.fullmatch(r"&\s*'((?:[^']|'')+)'(?:\s+(.*))?", command)
        return [match[1].replace("''", "'"), *(match[2] or "").split()] if match else []
    # Git Bash status lines use forward slashes and shell quoting, including --pass-to.
    if "\\" in command and "--statusline" not in command:
        match = re.fullmatch(r'(?:"([^"]+)"|(\S+))(?:\s+(.*))?', command)
        if match:
            return [match[1] or match[2], *(match[3] or "").split()]
    try:
        return shlex.split(command)
    except ValueError:
        return []


def _own_arguments(command, args=None):
    """Only the executable decides ownership. An argv-style hook has no shell quoting."""
    if args is None:
        words = _command_words(command)
    elif isinstance(command, str) and isinstance(args, list) and all(isinstance(a, str) for a in args):
        words = [command, *args]
    else:
        return None
    if not words:
        return None
    program = _program_name(words[0])
    if program == "ah01":
        return words[1:]
    if PYTHON_NAME.match(program) and words[1:3] == ["-m", "ah01"]:
        return words[3:]
    return None


def own_hook_client(command, args=None):
    """Client of an exact ah01 hook call, given a command string or a complete config entry."""
    if isinstance(command, dict):
        if command.get("type", "command") != "command":
            return None
        for key in ("commandWindows", "command"):
            value = command.get(key)
            if isinstance(value, str):
                client = own_hook_client(value, command.get("args") if key == "command" else None)
                if client:
                    return client
        return None
    arguments = _own_arguments(command, args)
    if arguments is None or len(arguments) != 3 or arguments[:2] != ["--hook", "--client"]:
        return None
    return arguments[2] if arguments[2] in agents.SKILL_HOOK_AGENTS else None


def own_statusline(command):
    """For the status line call this installer writes: (True, wrapped command or ""), where the
    wrapped command is the one behind --pass-to. (False, "") for anything else."""
    arguments = _own_arguments(command)
    if arguments == ["--statusline"]:
        return True, ""
    if arguments is not None and len(arguments) == 3 and arguments[:2] == ["--statusline", "--pass-to"]:
        return True, arguments[2]
    return False, ""


# ---------------------------------------------------------------------------
# Skill
# ---------------------------------------------------------------------------

def _own_client(kind):
    """kind, if ah01 installs a skill and a hook for it (agy, claude, codex). Pi has neither: it gets
    its role card from the launcher, so nothing of it may ever land in another client's files."""
    if kind not in agents.SKILL_HOOK_AGENTS:
        raise ValueError(t("{kind} has no skill and no hook: ah01 gives it its role card at the start "
                           "(skill and hooks: {allowed}).", kind=kind, allowed=", ".join(agents.SKILL_HOOK_AGENTS)))
    return kind


def skill_dir(kind, env=None):
    base = {"claude": claude_dir, "codex": codex_home, "agy": agy_config_dir}[_own_client(kind)](env)
    return os.path.join(base, "skills", SKILL_NAME)


def packaged_skill(lang=None):
    """{installed file name: packaged source path} in the given language."""
    return {
        "SKILL.md": cards.skill_file(lang),
        "DESIGN_AND_CONTENT.md": cards.design_guide_file(lang),
        "REVIEW_PROFILES.md": cards.review_profiles_file(lang),
        "SYSTEM_AND_OPS.md": cards.ops_guide_file(lang),
    }


def _read(path):
    try:
        with open(path, encoding="utf-8") as handle:
            return handle.read()
    except (OSError, UnicodeError):
        return None


def _read_bytes(path):
    """The bytes of a file, or None if it cannot be read. Says nothing about whether it exists."""
    try:
        with open(path, "rb") as handle:
            return handle.read()
    except OSError:
        return None


def _mode(path):
    """Permission bits of an existing file, or None."""
    try:
        return stat.S_IMODE(os.stat(path).st_mode)
    except OSError:
        return None


def _write(path, content, mode=None):
    """Replaces `path` atomically with `content` (text, written as UTF-8, or bytes as they are). An
    existing file keeps its permission bits, so a config that is private (0600) stays private. A new
    file gets `mode`, or what the umask allows. If both are there, the stricter of the two wins: `mode`
    is an upper limit, and a file that already exists with more open bits never widens it again. The
    temporary file is created owner-only and gets its final bits before it takes the place of the old
    file, so the new content is never readable more widely."""
    data = content.encode("utf-8") if isinstance(content, str) else content
    keep = _mode(path)
    if keep is not None and mode is not None:
        final = keep & mode
    else:
        final = keep if keep is not None else mode
    tmp = f"{path}.{os.getpid()}.tmp"
    try:
        os.unlink(tmp)
    except OSError:
        pass
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600 if final is not None else 0o666)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            if final is not None:
                _platform.fchmod_if_supported(handle.fileno(), final)
        _platform.replace_atomic(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _packaged_bytes(lang=None):
    """{installed file name: bytes of the packaged file}. OSError if a packaged file is missing."""
    found = {}
    for name, source in packaged_skill(lang).items():
        data = _read_bytes(source)
        if data is None:
            raise OSError(t("The packaged file {path} is missing.", path=source))
        found[name] = data
    return found


def _is_shipped_file(name, data, shipped):
    """True if `data` matches a current packaged skill file (EN/DE) or a known previous release."""
    return (
        any(files.get(name) == data for files in shipped)
        or hashlib.sha256(data).hexdigest() in _PREVIOUS_PACKAGED_SHA256.get(name, ())
    )


def _keep_skill_copy(target, name, old, shipped):
    """Keeps `old`, the content of `target`, next to it and returns the path of the copy. A copy that
    is already there is never lost: <name>.bak is taken when it is free, or when it is a regular file
    that only holds a text ah01 shipped itself (that text can always be had again). Otherwise
    the next free name <name>.bak.1, <name>.bak.2 ... takes the copy. A new copy is created with
    O_CREAT | O_EXCL: a name that was taken just now, or a symlink at its place, is never
    written through, the next name is tried instead. The copy is never more open than the file. A
    folder at the place of <name>.bak, no free name or a copy that cannot be written ends with an
    OSError before anything was replaced."""
    first = target + ".bak"
    mode = _mode(target)
    if os.path.isdir(first) and not os.path.islink(first):
        raise IsADirectoryError(errno.EISDIR, os.strerror(errno.EISDIR), first)
    if os.path.isfile(first) and not os.path.islink(first):
        kept = _read_bytes(first)
        if kept is not None and _is_shipped_file(name, kept, shipped):
            # _write enforces the stricter of the two modes, also over an older copy with wider bits.
            _write(first, old, mode=mode)
            return first
    for backup in [first] + [f"{first}.{number}" for number in range(1, SKILL_BACKUP_LIMIT + 1)]:
        try:
            # Check for a dangling link as well: O_EXCL alone is insufficient on Windows.
            fd = _platform.open_file(backup, os.O_WRONLY | os.O_CREAT | os.O_EXCL)
        except FileExistsError:
            continue                    # taken, also by a symlink or a folder: it stays as it is
        try:
            with os.fdopen(fd, "wb") as handle:
                handle.write(old)
                handle.flush()
                if mode is not None:
                    _platform.fchmod_if_supported(handle.fileno(), mode)
        except BaseException:
            try:
                os.unlink(backup)       # ours: O_EXCL created it in this call
            except OSError:
                pass
            raise
        return backup
    raise FileExistsError(errno.EEXIST, os.strerror(errno.EEXIST), f"{first}.{SKILL_BACKUP_LIMIT}")


def install_skill_to(target_dir, lang=None, force=False):
    """Copies SKILL.md, DESIGN_AND_CONTENT.md, REVIEW_PROFILES.md and SYSTEM_AND_OPS.md into target_dir.

    A target that is a symlink is not written through unless `force` is set: it usually points to a
    skill that someone maintains elsewhere. An existing file with different content is kept as
    <name>.bak, byte for byte and never with wider permission bits. A <name>.bak that is already
    there is never replaced by a file that ah01 ships itself: after a change of language or an
    upgrade the copy still holds the text that was there before ah01 came. A <name>.bak that holds
    a text of your own is never replaced at all: the next file of your own goes to <name>.bak.1,
    <name>.bak.2 ... (_keep_skill_copy). Whether a file exists and whether it can be read are two
    questions: a file that is there but cannot be read, is no regular file, or cannot be copied is
    never replaced, the call ends with an OSError instead. Returns dict(dir, status, files, note) and,
    when files were installed, backups: status is installed, updated, unchanged or skipped; backups
    maps each file that was kept in this call to the path of its copy, and note names these copies."""
    target_dir = os.path.abspath(os.path.expanduser(target_dir))
    if os.path.islink(target_dir) and not force:
        return {"dir": target_dir, "status": "skipped", "files": [],
                "note": t("{path} is a symlink to {target}. Left untouched (use --force to write through it).",
                          path=target_dir, target=os.path.realpath(target_dir))}
    if os.path.lexists(target_dir) and not os.path.isdir(target_dir):
        return {"dir": target_dir, "status": "skipped", "files": [],
                "note": t("{path} exists and is not a directory.", path=target_dir)}
    packaged = _packaged_bytes(lang)
    shipped = [_packaged_bytes(code) for code in ("en", "de")]
    os.makedirs(target_dir, exist_ok=True)
    changed, existed, backups = [], False, {}
    for name, data in packaged.items():
        target = os.path.join(target_dir, name)
        if os.path.lexists(target):
            if not os.path.isfile(target):
                raise OSError(t("{path} exists and is not a regular file. Left untouched.", path=target))
            try:
                with open(target, "rb") as handle:
                    old = handle.read()
            except OSError as exc:
                raise OSError(t("{path} exists and cannot be read ({error}). Left untouched.", path=target,
                                error=exc.strerror or exc))
            if old == data:
                existed = True
                continue
            existed = True
            # A packaged text can be had again at any time. The copy that is already there may be the
            # only one of the user's own file: it stays.
            replaceable = _is_shipped_file(name, old, shipped)
            if not (replaceable and os.path.lexists(target + ".bak")):
                try:
                    backups[name] = _keep_skill_copy(target, name, old, shipped)
                except OSError as exc:
                    raise OSError(t("{path} cannot be kept as {backup} ({error}). Left untouched.",
                                    path=target, backup=target + ".bak", error=exc.strerror or exc))
        _write(target, data)
        changed.append(name)
    status = "unchanged" if not changed else ("updated" if existed else "installed")
    note = "; ".join(f"{name} -> {os.path.basename(path)}" for name, path in backups.items())
    return {"dir": target_dir, "status": status, "files": changed, "backups": backups, "note": note}


def skill_status(kind, env=None, lang=None):
    """State of the installed skill of one client: missing, current or differs. A SKILL.md that is
    there counts as installed, also when it cannot be read or is no UTF-8 text: then it differs."""
    folder = skill_dir(kind, env)
    if not os.path.lexists(os.path.join(folder, "SKILL.md")):
        return {"dir": folder, "status": "missing"}
    found = {name: _read_bytes(os.path.join(folder, name)) for name in INSTALLED_FILES}
    try:
        packaged = [_packaged_bytes(code) for code in ("en", "de")]
    except OSError:
        packaged = []
    return {"dir": folder, "status": "current" if found in packaged else "differs"}


# -- The receipt: where --install-skill wrote to ------------------------------

def receipt_file(env=None):
    return os.path.join(runs.state_dir(env), RECEIPT_NAME)


def read_receipt(env=None):
    """{skill folder: agent} of the folders --install-skill wrote to. Empty if nothing is noted or the
    file cannot be read."""
    try:
        with open(receipt_file(env), encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        return {}
    skills = data.get("skills") if isinstance(data, dict) else None
    if not isinstance(skills, dict):
        return {}
    return {folder: entry.get("agent") for folder, entry in skills.items()
            if isinstance(folder, str) and os.path.isabs(folder) and isinstance(entry, dict)
            and entry.get("agent") in agents.SKILL_HOOK_AGENTS}


def _write_receipt(noted, env=None):
    path = receipt_file(env)
    if not noted:
        try:
            os.unlink(path)
        except FileNotFoundError:
            pass
        return
    data = {"schema_version": RECEIPT_VERSION,
            "skills": {folder: {"agent": noted[folder]} for folder in sorted(noted)}}
    runs.write_atomic(path, json.dumps(data, ensure_ascii=False, indent=2) + "\n", mode=0o600)


def install_skill_for(kind, lang=None, force=False, env=None):
    """Installs the skill for one client and notes its folder in the receipt, so --uninstall-skill
    later knows that ah01 itself put the handbook there."""
    result = install_skill_to(skill_dir(kind, env), lang, force)
    if result["status"] in ("installed", "updated", "unchanged"):
        noted = read_receipt(env)
        if noted.get(result["dir"]) != kind:
            noted[result["dir"]] = kind
            try:
                _write_receipt(noted, env)
            except OSError as exc:
                result["note"] = t("The installation could not be noted in {path} ({error}). To remove this "
                                   "skill later, name the agent: ah01 --uninstall-skill --target {kind}",
                                   path=receipt_file(env), error=exc.strerror or exc, kind=kind)
    return result


def uninstall_skill_from(target_dir):
    """Takes ah01's handbook out of one skill folder. Only a file that is byte for byte the packaged
    handbook (English or German, current or a known previous release) goes: an edited file, a file
    of your own, an unknown version and the .bak copies stay. A folder that is a symlink is not
    entered. The folder itself goes only if it is empty afterwards. Returns dict(dir, status, files,
    kept, note): status is removed (at least one file went), kept (files are there, none is the
    packaged one), missing or skipped."""
    target_dir = os.path.abspath(os.path.expanduser(target_dir))
    result = {"dir": target_dir, "status": "missing", "files": [], "kept": [], "note": ""}
    if os.path.islink(target_dir):
        return dict(result, status="skipped",
                    note=t("{path} is a symlink to {target}. Left untouched: that skill is maintained elsewhere.",
                           path=target_dir, target=os.path.realpath(target_dir)))
    if not os.path.isdir(target_dir):
        return result
    packaged = [_packaged_bytes(code) for code in ("en", "de")]
    for name in INSTALLED_FILES:
        path = os.path.join(target_dir, name)
        if not os.path.lexists(path):
            continue
        content = None if os.path.islink(path) or not os.path.isfile(path) else _read_bytes(path)
        if content is not None and _is_shipped_file(name, content, packaged):
            os.unlink(path)
            result["files"].append(name)
        else:
            result["kept"].append(name)
    try:
        os.rmdir(target_dir)   # only an empty folder goes
    except OSError:
        pass
    if result["files"]:
        result["status"] = "removed"
    elif result["kept"]:
        result["status"] = "kept"
    if result["kept"]:
        result["note"] = t("Kept, because it is not the packaged handbook: {names}", names=", ".join(result["kept"]))
    return result


def uninstall_skills(kinds=None, env=None):
    """Removes the installed skill. Without `kinds` only from the folders the receipt names: the ones
    --install-skill wrote to. With `kinds` from the skill folder of these clients, noted or not: then
    the caller has chosen them. Returns {label: result of uninstall_skill_from}; an empty dict means
    that nothing is noted. A folder that was dealt with leaves the receipt."""
    noted = read_receipt(env)
    if kinds is None:
        todo = [(folder, noted[folder]) for folder in sorted(noted)]
    else:
        todo = []
        for kind in kinds:
            folders = [skill_dir(kind, env)] + [folder for folder in sorted(noted) if noted[folder] == kind]
            todo += [(os.path.abspath(folder), kind) for folder in dict.fromkeys(map(os.path.abspath, folders))]
    results, labels = {}, {}
    for folder, kind in todo:
        labels[kind] = labels.get(kind, 0) + 1
        label = kind if labels[kind] == 1 else f"{kind} ({labels[kind]})"
        try:
            results[label] = uninstall_skill_from(folder)
        except OSError as exc:
            results[label] = {"dir": folder, "status": "error", "files": [], "kept": [], "note": str(exc)}
            continue
        if results[label]["status"] != "skipped":
            noted.pop(folder, None)
    if todo:
        try:
            _write_receipt(noted, env)
        except OSError:
            pass
    return results


# ---------------------------------------------------------------------------
# Hooks
# ---------------------------------------------------------------------------

def hook_file(kind, env=None):
    _own_client(kind)
    if kind == "claude":
        return os.path.join(claude_dir(env), "settings.json")
    if kind == "codex":
        return os.path.join(codex_home(env), "hooks.json")
    return os.path.join(agy_config_dir(env), "hooks.json")


def _load_json(path):
    """(data, error). A missing file is an empty object, an unreadable one is an error."""
    try:
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
    except FileNotFoundError:
        return {}, None
    except (OSError, ValueError) as exc:
        return None, str(exc)
    if not isinstance(data, dict):
        return None, "not a JSON object"
    return data, None


def _protect_backup(path):
    """Closes an existing <file>.bak-ah01 that is open to others: an older version of this installer
    created the copy with the bits of the config (often 0644), and it holds the whole client config.
    Only the permission bits change, never the content. Returns the backup path if it was closed."""
    if not _platform.is_posix_mode_enforced():
        return None
    backup = os.path.realpath(path) + ".bak-ah01"
    try:
        info = os.lstat(backup)
    except OSError:
        return None
    if not stat.S_ISREG(info.st_mode) or not stat.S_IMODE(info.st_mode) & ~BACKUP_MODE:
        return None
    os.chmod(backup, BACKUP_MODE)
    return backup


def _backup(path):
    """Keeps the first version of a config file as <file>.bak-ah01. The copy holds the whole client
    config, so it is created readable by the owner only (0600), whatever the original allows. A copy
    that already exists is never overwritten; one that is open to others is closed."""
    backup = path + ".bak-ah01"
    if os.path.lexists(backup):
        _protect_backup(path)
        return
    if not os.path.isfile(path):
        return
    try:
        fd = os.open(backup, os.O_WRONLY | os.O_CREAT | os.O_EXCL, BACKUP_MODE)
    except FileExistsError:
        return
    with os.fdopen(fd, "wb") as copy, open(path, "rb") as source:
        shutil.copyfileobj(source, copy)


def _backup_notes(path):
    """Closes an open backup of an earlier run before anything else happens, and says so."""
    closed = _protect_backup(path)
    if not closed:
        return []
    return [t("The existing backup {path} was readable by others. It is now readable by you only "
              "(mode 0600), its content is unchanged.", path=closed)]


def _save_json(path, data):
    """Writes a client config. A config that is a symlink is written through, the link itself stays."""
    path = os.path.realpath(path)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    _backup(path)
    _write(path, json.dumps(data, ensure_ascii=False, indent=2) + "\n")


def _is_own_command(entry):
    """True for a single hook entry whose command is ah01's own hook call (see own_hook_client)."""
    return isinstance(entry, dict) and own_hook_client(entry) is not None


def _without_own(entries):
    """The entries of one event without ah01's command. A group ({"hooks": [...]}) only loses that one
    command and keeps its other members; it goes only when nothing else was in it. Entries without an
    ah01 command are returned as they are."""
    kept = []
    for entry in entries:
        if _is_own_command(entry):
            continue
        if isinstance(entry, dict) and isinstance(entry.get("hooks"), list):
            inner = [hook for hook in entry["hooks"] if not _is_own_command(hook)]
            if len(inner) != len(entry["hooks"]):
                if not inner:
                    continue
                entry = dict(entry, hooks=inner)
        kept.append(entry)
    return kept


def _remove_own(data, kind):
    """Takes ah01's hook commands out of a parsed client config, in place. Only an event list or an
    Antigravity group that became empty through that is dropped; everything else stays as it is."""
    if kind == "agy":
        for key in list(data):
            group = data[key]
            if not isinstance(group, dict) or not isinstance(group.get("PreInvocation"), list):
                continue
            kept = _without_own(group["PreInvocation"])
            if kept == group["PreInvocation"]:
                continue
            if kept:
                group["PreInvocation"] = kept
            else:
                del group["PreInvocation"]
                if not group:
                    del data[key]
        return
    hooks = data.get("hooks") if isinstance(data.get("hooks"), dict) else {}
    for event in list(hooks):
        if not isinstance(hooks[event], list):
            continue
        kept = _without_own(hooks[event])
        if kept == hooks[event]:
            continue
        if kept:
            hooks[event] = kept
        else:
            del hooks[event]


def _commands(data, kind):
    """All hook entries of the events ah01 uses, for one client's config data."""
    found = []
    if kind == "agy":
        groups = [group.get("PreInvocation") for group in data.values() if isinstance(group, dict)]
    else:
        hooks = data.get("hooks") if isinstance(data.get("hooks"), dict) else {}
        groups = [hooks.get(event) for event in ("SessionStart", "UserPromptSubmit")]
    for group in groups:
        for entry in group if isinstance(group, list) else []:
            if not isinstance(entry, dict):
                continue
            for inner in [entry] + [h for h in entry.get("hooks") or [] if isinstance(h, dict)]:
                found.append(inner)
    return found


def hook_registered(kind, env=None):
    """True if the client's config calls `ah01 --hook --client <kind>`. Never raises."""
    try:
        data, error = _load_json(hook_file(kind, env))
        if error or not data:
            return False
        return any(own_hook_client(command) == kind for command in _commands(data, kind))
    except Exception:
        return False


def _toml_values(text):
    """{(table, key): value as written} for the simple `key = value` lines of a TOML file, table None
    above the first [table]. Reads just enough TOML for single settings on Python 3.10, which has no
    tomllib: comments, multi-line strings and the lines of a multi-line array never count as settings."""
    text = TOML_TOKEN.sub(lambda token: '""' if token[1] else token[2] or "", text.removeprefix("\ufeff"))
    values, table, depth = {}, None, 0
    for line in map(str.strip, text.split("\n")):
        if depth == 0 and line.startswith("["):
            table = line.strip("[] \t").strip("\"'")
            continue
        pair = re.match(r"""(["']?)([\w-]+)\1\s*=\s*(.*)""", line) if depth == 0 else None
        if pair:
            values[table, pair[2]] = pair[3]
        bare = TOML_TOKEN.sub("", line)
        depth += bare.count("[") + bare.count("{") - bare.count("]") - bare.count("}")
    return values


def codex_hooks_enabled(env=None):
    """True/False from `hooks = ...` under [features] in Codex's config.toml, None if not stated."""
    text = _read(os.path.join(codex_home(env), "config.toml"))
    value = _toml_values(text or "").get(("features", "hooks"))
    return {"true": True, "false": False}.get(value)


def hook_active(kind, env=None):
    """True if the client's hook is registered and will run. Codex only runs hooks with `hooks = true`
    under [features]: a registered hook with the feature off or not stated does nothing. Pi has no hook."""
    if kind not in agents.SKILL_HOOK_AGENTS or not hook_registered(kind, env):
        return False
    return kind != "codex" or codex_hooks_enabled(env) is True


def guard_rules(kind):
    """The recommended permissions.deny entries of a client on this system, empty if it has none."""
    extra = POWERSHELL_GUARD_RULES if kind == "claude" and _platform.IS_WINDOWS else ()
    return GUARD_RULES.get(kind, ()) + extra


def client_permissions_state(kind, env=None):
    """Whether a client works without approval prompts (YOLO mode), read from its own config:
    dict(file, autonomous, missing), where missing names the settings of AUTONOMOUS_SETTINGS that are
    absent or have another value. A missing, unreadable or broken file never raises: all are missing."""
    if _own_client(kind) == "codex":
        path = os.path.join(codex_home(env), "config.toml")
    else:
        path = agy_settings_file(env) if kind == "agy" else hook_file(kind, env)
    try:
        if kind == "codex":
            found = {key: value[1:-1] for (table, key), value in _toml_values(_read(path) or "").items()
                     if table is None and re.fullmatch(r""""[^"\\]*"|'[^']*'""", value)}
        else:
            data = _load_json(path)[0] or {}
            permissions = data.get("permissions")
            mode = permissions.get("defaultMode") if isinstance(permissions, dict) else None
            found = {**data, "permissions.defaultMode": mode}
    except Exception:
        found = {}
    missing = [key for key, value in AUTONOMOUS_SETTINGS[kind]
               if type(found.get(key)) is not type(value) or found[key] != value]
    return {"file": path, "autonomous": not missing, "missing": missing}


def statusline_state(env=None):
    """How Claude Code's status line relates to the tap: ours, other (someone else's command), none."""
    data, error = _load_json(hook_file("claude", env))
    line = (data or {}).get("statusLine") if not error else None
    command = line.get("command") if isinstance(line, dict) else None
    if not isinstance(command, str) or not command.strip():
        return "none"
    return "ours" if own_statusline(command)[0] else "other"


def _windows_launcher(launcher):
    """Separate the path (possibly containing spaces) from the Python module fallback."""
    path = launcher.removesuffix(" -m ah01")
    prefix = ["-m", "ah01"] if path != launcher else []
    if path[:1] in ('"', "'") and path.endswith(path[0]):
        path = path[1:-1]
    return path, prefix


def _entry(kind, launcher):
    entry = {"type": "command", "timeout": HOOK_TIMEOUT_S}
    if not _platform.IS_WINDOWS:
        return dict(entry, command=f"{launcher} --hook --client {kind}")
    path, prefix = _windows_launcher(launcher)
    args = [*prefix, "--hook", "--client", kind]
    if kind == "claude":  # Direct invocation without a shell.
        return dict(entry, command=path, args=args)
    tail = " ".join(args)
    if kind == "codex":  # command is required even with the PowerShell override.
        escaped = path.replace("'", "''")
        return dict(entry, command=f"ah01 --hook --client {kind}", commandWindows=f"& '{escaped}' {tail}")
    return dict(entry, command=f'"{path}" {tail}')  # agy uses cmd.exe


def install_hooks_for(kind, env=None, launcher=None, wrap_statusline=False):
    """Registers the hook of one client. Idempotent: an existing ah01 command is replaced, everything
    else in the file stays, including other hooks that share a group with it. Returns dict(file,
    status, notes): status is installed, unchanged or error."""
    path = hook_file(kind, env)
    launcher = launcher or launcher_command()
    notes = _backup_notes(path)
    data, error = _load_json(path)
    if error:
        return {"file": path, "status": "error", "notes": notes + [
            t("{path} could not be parsed ({error}). Left untouched.", path=path, error=error)]}
    before = json.dumps(data, sort_keys=True)
    _remove_own(data, kind)
    if kind == "agy":
        group = data.get(AGY_HOOK_KEY)
        if not isinstance(group, dict):
            group = data[AGY_HOOK_KEY] = {}
        entries = group.get("PreInvocation") if isinstance(group.get("PreInvocation"), list) else []
        group["PreInvocation"] = entries + [_entry(kind, launcher)]
    else:
        hooks = data.get("hooks")
        if not isinstance(hooks, dict):
            hooks = data["hooks"] = {}
        for event in (("SessionStart", "UserPromptSubmit") if kind == "claude" else ("UserPromptSubmit",)):
            group = hooks.get(event) if isinstance(hooks.get(event), list) else []
            hooks[event] = group + [{"hooks": [_entry(kind, launcher)]}]
        if kind == "claude":
            notes += _install_statusline(data, launcher, wrap_statusline)
        elif codex_hooks_enabled(env) is not True:
            notes.append(t("Codex runs hooks only when its config.toml has `hooks = true` under [features]. "
                           "Codex also asks once to trust a new hook."))
    if json.dumps(data, sort_keys=True) == before:
        return {"file": path, "status": "unchanged", "notes": notes}
    _save_json(path, data)
    return {"file": path, "status": "installed", "notes": notes}


def _install_statusline(data, launcher, wrap):
    """Sets Claude Code's status line to the tap when there is none. An existing status line of
    someone else is only wrapped on request, and then keeps running through --pass-to."""
    if _platform.IS_WINDOWS:
        path, prefix = _windows_launcher(launcher)
        path = path.replace("\\", "/")
        # Double quotes protect spaces and apostrophes in Git Bash. Avoid shell expansion too.
        quoted = shlex.quote(path) if any(c in path for c in "$\x60") else f'"{path}"'
        launcher = " ".join([quoted, *prefix])
    line = data.get("statusLine")
    command = line.get("command") if isinstance(line, dict) else None
    ours, wrapped = own_statusline(command)
    if ours:
        data["statusLine"] = dict(line, command=f"{launcher} --statusline"
                                  + (f" --pass-to {shlex.quote(wrapped)}" if wrapped else ""))
        return []
    if isinstance(command, str) and command.strip():
        if not wrap:
            return [t("Claude Code already has a status line. It was left as it is, so the context level of "
                      "Claude sessions stays unknown. To keep your status line and measure the context, run "
                      "`ah01 --install-hooks --target claude --wrap-statusline`.")]
        data["statusLine"] = dict(line, command=f"{launcher} --statusline --pass-to {shlex.quote(command)}")
        return [t("The existing status line now runs through `ah01 --statusline --pass-to`.")]
    data["statusLine"] = {"type": "command", "command": f"{launcher} --statusline"}
    return []


def uninstall_hooks_for(kind, env=None):
    """Removes ah01's own hook commands from one client's config; other hooks stay, also those in the
    same group. A wrapped status line gets its original command back. Returns dict(file, status):
    removed, unchanged or error."""
    path = hook_file(kind, env)
    notes = _backup_notes(path)
    data, error = _load_json(path)
    if error:
        return {"file": path, "status": "error", "notes": notes + [
            t("{path} could not be parsed ({error}). Left untouched.", path=path, error=error)]}
    before = json.dumps(data, sort_keys=True)
    _remove_own(data, kind)
    if kind != "agy":
        line = data.get("statusLine")
        command = line.get("command") if isinstance(line, dict) else None
        ours, wrapped = own_statusline(command)
        if ours:
            if wrapped:
                data["statusLine"] = dict(line, command=wrapped)
            else:
                del data["statusLine"]
    if json.dumps(data, sort_keys=True) == before:
        return {"file": path, "status": "unchanged", "notes": notes}
    _save_json(path, data)
    return {"file": path, "status": "removed", "notes": notes}


def targets(value, enabled=agents.SKILL_HOOK_AGENTS):
    """Agents named by a --target value: one agent, a comma separated list, or "all" (= the enabled ones
    that have a skill and a hook). Pi is no target: it has neither."""
    names = [part.strip().lower() for part in str(value or "all").split(",") if part.strip()]
    if not names or "all" in names:
        return [kind for kind in enabled if kind in agents.SKILL_HOOK_AGENTS]
    for name in names:
        if name in agents.VALID_AGENTS:
            _own_client(name)
    unknown = [name for name in names if name not in agents.VALID_AGENTS]
    if unknown:
        raise ValueError(t("Unknown target {names} (allowed: claude, codex, agy, all).", names=", ".join(unknown)))
    return list(dict.fromkeys(names))
