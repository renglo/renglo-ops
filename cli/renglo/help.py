"""Job-filtered help. Every command stays available; a section only chooses what to show."""

from __future__ import annotations

from dataclasses import dataclass, field

_ONLY = "Only the commands in this section."


# After the command, before the sentence. Lowercase so it stays out of the way.
_CLOUDS = {"aws": "aws", "azure": "az", "both": "aws az"}
_MARK_WIDTH = 6


@dataclass(frozen=True)
class Section:
    topic: str
    title: str
    commands: list[tuple[str, str, str]] = field(default_factory=list)
    sections: list[Section] = field(default_factory=list)

    def walk(self) -> list[Section]:
        found = [self]
        for child in self.sections:
            found.extend(child.walk())
        return found


# Sequences of work. A command can appear in more than one sequence.
SECTIONS: list[Section] = [
    Section(
        "start",
        "Get this checkout ready",
        [
            (
                "renglo doctor",
                "Check the BOM, the tenant file, the tools for this cloud, which jobs are ready, and whether declared peers are deployed.",
                "both",
            ),
            (
                "renglo init",
                "Answer a few questions and write renglo.yaml and .renglo/local.yaml.",
                "both",
            ),
            (
                "renglo config init",
                "Write renglo.yaml and .renglo/local.yaml, the same way as renglo init.",
                "both",
            ),
            (
                "renglo config check",
                "Validate renglo.yaml and compare github.repo with this checkout.",
                "both",
            ),
            (
                "renglo state show",
                "Print the tenant document this checkout resolved.",
                "both",
            ),
            (
                "renglo status",
                "Show the tenant file, accounts, and release pointer.",
                "both",
            ),
        ],
    ),
    Section(
        "greenfield",
        "Stand up one environment",
        [
            (
                "renglo doctor",
                "Check the BOM, the tenant file, the tools for this cloud, which jobs are ready, and whether declared peers are deployed.",
                "both",
            ),
            (
                "renglo init",
                "Answer a few questions and write renglo.yaml and .renglo/local.yaml.",
                "both",
            ),
            (
                "renglo config check",
                "Validate renglo.yaml and compare github.repo with this checkout.",
                "both",
            ),
            (
                "renglo status",
                "Show the tenant file, accounts, and release pointer.",
                "both",
            ),
            (
                "renglo account bootstrap --dry-run",
                "Print the account bootstrap and stop.",
                "both",
            ),
            (
                "renglo account bootstrap",
                "Prepare the account named by renglo.yaml so a deploy can run.",
                "both",
            ),
            (
                "renglo stack deploy --dry-run",
                "Show the hub deploy and stop before changing anything.",
                "both",
            ),
            (
                "renglo stack deploy",
                "Deploy the hub.",
                "both",
            ),
            (
                "renglo state local-config",
                "Preview local API and console files under .renglo/local-dev.",
                "both",
            ),
            (
                "renglo state local-config --dry-run",
                "Show those local files without writing them.",
                "both",
            ),
            (
                "renglo state local-config --apply",
                "Write env_config.py, run.sh, and the console env into the product workspace.",
                "both",
            ),
        ],
    ),
    Section(
        "registry",
        "Host a registry and publish a package",
        [
            (
                "renglo registry deploy --dry-run",
                "Show the publisher deploy and stop.",
                "both",
            ),
            (
                "renglo registry deploy",
                "Deploy this publisher's package feed.",
                "both",
            ),
            (
                "renglo registry show",
                "Print the feed addresses for this publisher.",
                "both",
            ),
            (
                "renglo registry check PACKAGE VERSION",
                "See whether that package version is already in this registry.",
                "aws",
            ),
            (
                "renglo publish --dry-run",
                "Print the build and upload for the package in this directory.",
                "both",
            ),
            (
                "renglo publish",
                "Build the package in this directory and upload it.",
                "both",
            ),
        ],
    ),
    Section(
        "extensions",
        "Place extensions and deploy their peers",
        [
            (
                "renglo state show",
                "Print the tenant document, including placement.",
                "both",
            ),
            (
                "renglo extension tree",
                "List each extension handle, where it is placed, and its package.",
                "both",
            ),
            (
                "renglo extension show HANDLE",
                "Show one handle: hub or peer, Python package, and npm name.",
                "both",
            ),
            (
                "renglo extension workflows check",
                "Compare each extension publish workflow and package config with renglo-ops.",
                "both",
            ),
            (
                "renglo extension workflows sync",
                "Copy the shared publish workflow into each extension. Leaves package configs in place.",
                "both",
            ),
            (
                "renglo peer list",
                "List peers from placement, with compute type and extension handles.",
                "both",
            ),
            (
                "renglo peer show PEER",
                "Show one peer's compute and the extensions placed on it.",
                "both",
            ),
            (
                "renglo peer deploy --peer-id PEER --dry-run",
                "Show that peer deploy and stop.",
                "both",
            ),
            (
                "renglo peer deploy --peer-id PEER",
                "Deploy that peer.",
                "both",
            ),
            (
                "renglo stack deploy",
                "Deploy the hub after placement changes that the hub must pick up.",
                "both",
            ),
        ],
    ),
    Section(
        "pipeline",
        "Deploy what the BOM repository describes",
        [
            (
                "renglo bom workflows check",
                "Compare this BOM repo's deploy workflows with the bundle in renglo-ops.",
                "both",
            ),
            (
                "renglo bom workflows sync",
                "Copy the bundled deploy workflows into this BOM repo.",
                "both",
            ),
            (
                "renglo extension workflows check",
                "Compare each extension publish workflow and package config with renglo-ops.",
                "both",
            ),
            (
                "renglo extension workflows sync",
                "Copy the shared publish workflow into each extension.",
                "both",
            ),
            (
                "renglo wl check",
                "Compare the white-label workflows, build script, and package configs with renglo-ops.",
                "both",
            ),
            (
                "renglo wl sync",
                "Copy the shared white-label workflows and build script. Leaves package configs in place.",
                "both",
            ),
            (
                "renglo config check",
                "Validate renglo.yaml and compare github.repo with this checkout.",
                "both",
            ),
            (
                "renglo stack deploy",
                "Deploy the hub.",
                "both",
            ),
            (
                "renglo peer deploy --peer-id PEER",
                "Deploy that peer.",
                "both",
            ),
            (
                "renglo status",
                "Show the tenant file, accounts, and release pointer.",
                "both",
            ),
        ],
    ),
    Section(
        "auth",
        "Turn on federated sign-in",
        [
            (
                "renglo auth init",
                "Write auth/providers.yaml in the BOM repo, with this environment's secret names.",
                "both",
            ),
            (
                "renglo auth init --dry-run",
                "Print the auth/providers.yaml path and stop before writing.",
                "both",
            ),
            (
                "renglo auth apply --tenant-id TENANT",
                "Attach Google or Okta on the customer directory.",
                "azure",
            ),
            (
                "renglo stack deploy --stack a,b",
                "Deploy the hub so sign-in providers are attached.",
                "aws",
            ),
        ],
    ),
    Section(
        "operate",
        "Run a live environment",
        sections=[
            Section(
                "look",
                "See what is running",
                [
                    (
                        "renglo status",
                        "Show the tenant file, accounts, and release pointer.",
                        "both",
                    ),
                    (
                        "renglo status --live",
                        "Add live resource state and the URLs this environment publishes.",
                        "aws",
                    ),
                    (
                        "renglo state show",
                        "Print the tenant document this checkout resolved.",
                        "both",
                    ),
                    (
                        "renglo state live",
                        "Print the live platform settings for this environment.",
                        "aws",
                    ),
                    (
                        "renglo stack status",
                        "Show whether the hub is deployed.",
                        "both",
                    ),
                    (
                        "renglo stack status STACK",
                        "Show whether one part of the hub is deployed.",
                        "both",
                    ),
                    (
                        "renglo extension tree",
                        "List each extension handle, where it is placed, and its package.",
                        "both",
                    ),
                    (
                        "renglo extension show HANDLE",
                        "Show one handle: hub or peer, Python package, and npm name.",
                        "both",
                    ),
                ],
            ),
            Section(
                "hub",
                "Change the hub",
                [
                    (
                        "renglo account bootstrap",
                        "Prepare the account named by renglo.yaml so a deploy can run.",
                        "both",
                    ),
                    (
                        "renglo stack deploy --dry-run",
                        "Show the hub deploy and stop before changing anything.",
                        "both",
                    ),
                    (
                        "renglo stack deploy",
                        "Deploy the hub.",
                        "both",
                    ),
                    (
                        "renglo stack deploy --stack STACK",
                        "Deploy the hub, or one named part of it.",
                        "both",
                    ),
                    (
                        "renglo stack destroy --stack STACK --dry-run",
                        "Show the hub resources that would be deleted.",
                        "both",
                    ),
                    (
                        "renglo stack destroy --stack STACK --yes",
                        "Delete the hub, or one named part of it.",
                        "both",
                    ),
                    (
                        "renglo release hub",
                        "Build the hub application and publish it onto the running environment.",
                        "azure",
                    ),
                    (
                        "renglo release console",
                        "Build the console and publish it onto the running environment.",
                        "azure",
                    ),
                ],
            ),
            Section(
                "peers",
                "Check and change peers",
                [
                    (
                        "renglo peer list",
                        "List peers from placement, with compute type and extension handles.",
                        "both",
                    ),
                    (
                        "renglo peer show PEER",
                        "Show one peer's compute and the extensions placed on it.",
                        "both",
                    ),
                    (
                        "renglo peer status",
                        "Show whether each peer is deployed.",
                        "both",
                    ),
                    (
                        "renglo peer status --peer-id PEER",
                        "Show whether one peer is deployed.",
                        "both",
                    ),
                    (
                        "renglo peer deploy --peer-id PEER --dry-run",
                        "Show that peer deploy and stop.",
                        "both",
                    ),
                    (
                        "renglo peer deploy --peer-id PEER",
                        "Deploy that peer.",
                        "both",
                    ),
                    (
                        "renglo peer destroy --peer-id PEER --dry-run",
                        "Show the peer that would be deleted.",
                        "both",
                    ),
                    (
                        "renglo peer destroy --peer-id PEER --yes",
                        "Delete that peer.",
                        "both",
                    ),
                    (
                        "renglo release peer --peer-id PEER",
                        "Build that peer and publish it onto the running environment.",
                        "azure",
                    ),
                ],
            ),
            Section(
                "mail",
                "Turn on mail",
                [
                    (
                        "renglo email sender-status",
                        "Show whether the sender is verified and outbound mail is still limited.",
                        "aws",
                    ),
                    (
                        "renglo email verify-sender",
                        "Start verification for the From address or its domain.",
                        "aws",
                    ),
                    (
                        "renglo email allow ADDRESS",
                        "Allow mail to that recipient while outbound mail is still limited.",
                        "aws",
                    ),
                    (
                        "renglo email allow-status",
                        "List verified senders and whether outbound mail is still limited.",
                        "aws",
                    ),
                ],
            ),
            Section(
                "webhook",
                "Send a portfolio's webhooks to staging",
                [
                    (
                        "renglo webhook status",
                        "Show the callback URL and whether any portfolio is pointed at staging.",
                        "aws",
                    ),
                    (
                        "renglo webhook stage PORTFOLIO",
                        "Deliver that portfolio's webhooks to the staging API.",
                        "aws",
                    ),
                    (
                        "renglo webhook unstage PORTFOLIO",
                        "Deliver that portfolio's webhooks to production again.",
                        "aws",
                    ),
                ],
            ),
            Section(
                "people",
                "Add an admin and invite a user",
                [
                    (
                        "renglo admin create EMAIL",
                        "Create that admin and print the console setup link.",
                        "aws",
                    ),
                    (
                        "renglo admin show EMAIL",
                        "Show that admin's status.",
                        "aws",
                    ),
                    (
                        "renglo user invite EMAIL --team TEAM --portfolio PORTFOLIO",
                        "Invite that person onto a team in a portfolio.",
                        "aws",
                    ),
                    (
                        "renglo developer grant PRINCIPAL",
                        "Grant that person access to this environment's resources.",
                        "azure",
                    ),
                ],
            ),
        ],
    ),
]


def _index() -> dict[str, Section]:
    found: dict[str, Section] = {}
    for section in SECTIONS:
        for item in section.walk():
            found[item.topic] = item
    return found


_BY_TOPIC = _index()

PATHS: dict[str, list[str]] = {
    topic: [command for section in item.walk() for command, _blurb, _cloud in section.commands]
    for topic, item in _BY_TOPIC.items()
}


def _width(sections: list[Section], *, include_root_help: bool) -> int:
    names = ["renglo help"] if include_root_help else []
    for section in sections:
        for item in section.walk():
            names.append(f"renglo help {item.topic}")
            names.extend(command for command, _blurb, _cloud in item.commands)
    return max(len(name) for name in names)


def _row(command: str, blurb: str, width: int, mark: str = "") -> str:
    return f"  {command:<{width}}  {mark:<{_MARK_WIDTH}}  {blurb}"


def _render_section(section: Section, width: int, depth: int = 0) -> list[str]:
    lines = [
        f"{'  ' * depth}{section.title}",
        _row(f"renglo help {section.topic}", _ONLY, width),
    ]
    for command, blurb, cloud in section.commands:
        lines.append(_row(command, blurb, width, _CLOUDS[cloud]))
    for child in section.sections:
        lines.append("")
        lines.extend(_render_section(child, width, depth + 1))
    return lines


def _shortcuts() -> list[str]:
    width = _width(SECTIONS, include_root_help=False)
    lines = [
        _row("renglo help", "Every command, grouped by the job you are doing.", width),
    ]
    for section in SECTIONS:
        for item in section.walk():
            lines.append(_row(f"renglo help {item.topic}", item.title, width))
    return lines


def render(topic: str = "") -> str:
    topic = (topic or "").strip().lower()
    if not topic:
        width = _width(SECTIONS, include_root_help=True)
        lines = [
            "renglo — environment control plane",
            "aws, az, or aws az, after the command.",
            "",
            _row("renglo help", "Every command, grouped by the job you are doing.", width),
            "",
        ]
        for index, section in enumerate(SECTIONS):
            if index:
                lines.append("")
            lines.extend(_render_section(section, width))
        return "\n".join(lines) + "\n"
    section = _BY_TOPIC.get(topic)
    if section is None:
        lines = [f"There is no section named {topic}.", ""]
        lines.extend(_shortcuts())
        return "\n".join(lines) + "\n"
    width = _width([section], include_root_help=False)
    lines = ["aws, az, or aws az, after the command.", ""]
    lines.extend(_render_section(section, width))
    return "\n".join(lines) + "\n"
