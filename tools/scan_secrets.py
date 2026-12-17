#!/usr/bin/env python3
"""Secret scanner for tracked and untracked-not-ignored files, with --selftest mutation checks.

The files come from `git ls-files --cached --others --exclude-standard`: what is tracked plus what a
`git add .` would pick up. Nothing is skipped silently: a file with a NUL byte is scanned as UTF-16/32
(when it has a BOM) or as Latin-1 and, unless listed in BINARY_ALLOWLIST, is itself a finding. A submodule (a
gitlink) or a repository nested in the tree holds no content that this scan can read, so it is an error, never a
clean pass: scan it on its own with `--root <path>`, or take it out of the repository.

--selftest builds a throwaway git repository and runs the SAME scan_repo() used on the real
repository, so a regression in the listing, the decoding, the extensions or the allowlist fails it.

Exit codes: 0 clean; 1 findings; 2 the gate could not look (git failed, empty list, unreadable file).
"""

from __future__ import annotations

import argparse
import codecs
import errno
import os
import re
import subprocess
import sys
import tempfile
from collections.abc import Callable, Collection, Mapping
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

FORBIDDEN_EXTENSIONS = (".p8", ".key", ".p12", ".pfx", ".jks", ".keystore", ".der")

# Binary files accepted without a finding (path relative to the root, "/" separators). Empty on
# purpose: on 2026-12-09 no file of the repository has a NUL byte (the real scan proves it).
# Accepting a binary means listing its path here, in a reviewed change.
BINARY_ALLOWLIST: frozenset[str] = frozenset()

# A token ends where its own alphabet ends, so the boundaries are lookarounds on that alphabet and not \b. \b sits
# between a word character and a non-word one: after a key whose last character is "-" and that ends the line or is
# followed by a space (one Google key in 64) there are two non-word characters and no \b, so the key went unseen.
# The same lookahead refuses a 40th character of the alphabet, so a longer token is not read as a key.
# On the left only a word character glues a key to what precedes it, as it did for \b: a "-" before the key is a
# separator (api-key-AIza...), so the lookbehind has no "-" even for the Google key, whose alphabet has one. On the
# right the key itself may continue with "-", so its lookahead has it.
_NO_WORD_CHAR_BEFORE = r"(?<![0-9A-Za-z_])"
_NO_WORD_CHAR_AFTER = r"(?![0-9A-Za-z_])"  # the alphabet of an AWS key id has no "-" or "_": what \b guarded
_NO_KEY_CHAR_AFTER = r"(?![0-9A-Za-z_-])"  # the alphabet of a Google key includes "-" and "_"

SECRET_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    # PEM / OpenSSH / PKCS#8 headers and the PGP armor ("PRIVATE KEY BLOCK").
    ("private_key_pem", re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY(?: BLOCK)?-----")),
    # Real tokens are gh[pousr]_ followed by 36 base62 characters: no "_" inside, so identifiers such as
    # ghs_connection_timeout_seconds do not match.
    ("github_token", re.compile(_NO_WORD_CHAR_BEFORE + r"gh[pousr]_[A-Za-z0-9]{36,}")),
    ("github_pat", re.compile(_NO_WORD_CHAR_BEFORE + r"github_pat_[A-Za-z0-9_]{20,}" + _NO_WORD_CHAR_AFTER)),
    # AKIA: long-term access key id; ASIA: temporary (STS) credential, a secret as well.
    ("aws_access_key", re.compile(_NO_WORD_CHAR_BEFORE + r"(?:AKIA|ASIA)[0-9A-Z]{16}" + _NO_WORD_CHAR_AFTER)),
    ("slack_token", re.compile(_NO_WORD_CHAR_BEFORE + r"xox[baprs]-[A-Za-z0-9-]{10,}" + _NO_KEY_CHAR_AFTER)),
    ("google_api_key", re.compile(_NO_WORD_CHAR_BEFORE + r"AIza[0-9A-Za-z_-]{35}" + _NO_KEY_CHAR_AFTER)),
    ("jwt_token", re.compile(_NO_WORD_CHAR_BEFORE + r"eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}" + _NO_KEY_CHAR_AFTER)),
    ("anthropic_api_key", re.compile(_NO_WORD_CHAR_BEFORE + r"sk-ant-[A-Za-z0-9_-]{20,}")),
    # Vendors that mark their tokens with a prefix of their own, which keeps false positives rare. Length and alphabet
    # of each are the ones in the public rules of gitleaks (config/gitleaks.toml), read on 2026-12-09. A token of fixed
    # length ends where its alphabet ends (the lookahead), so a longer run is not read as a key; a family whose tail
    # grows from one version to the next (Stripe, the OpenAI project keys, GitLab) is open on the right.
    # Stripe: live secret and restricted keys. sk_test_ (test mode) and pk_live_ (publishable, public by design) are no
    # secret of production and stay out.
    ("stripe_live_key", re.compile(_NO_WORD_CHAR_BEFORE + r"[sr]k_live_[0-9A-Za-z]{24,}")),
    # OpenAI: the prefixed keys (project, service account, admin) and the legacy "sk-" followed by 48 alphanumerics.
    # The legacy one cannot catch "sk-ant-" (Anthropic): "ant-" breaks the run of alphanumerics right after "sk-".
    ("openai_api_key", re.compile(_NO_WORD_CHAR_BEFORE + r"sk-(?:proj|svcacct|admin)-[A-Za-z0-9_-]{20,}")),
    ("openai_legacy_api_key", re.compile(_NO_WORD_CHAR_BEFORE + r"sk-[A-Za-z0-9]{48}" + _NO_WORD_CHAR_AFTER)),
    # The alphabet of an npm token has no "_": an identifier such as npm_config_user_agent does not match.
    ("npm_token", re.compile(_NO_WORD_CHAR_BEFORE + r"npm_[A-Za-z0-9]{36}" + _NO_WORD_CHAR_AFTER)),
    ("gitlab_pat", re.compile(_NO_WORD_CHAR_BEFORE + r"glpat-[0-9A-Za-z_-]{20,}")),
    # SG.<22>.<43>, both parts in base64url: the alphabet has "-" and "_", so the lookahead is the one of the Google key.
    ("sendgrid_api_key", re.compile(_NO_WORD_CHAR_BEFORE + r"SG\.[0-9A-Za-z_-]{22}\.[0-9A-Za-z_-]{43}" + _NO_KEY_CHAR_AFTER)),
    # The URL is the secret: anyone who has it posts to the channel. Workspace and app ids are T and B followed by
    # uppercase letters and digits; the documentation placeholder (T/B/X) is too short to match.
    ("slack_webhook", re.compile(_NO_WORD_CHAR_BEFORE + r"hooks\.slack\.com/services/T[0-9A-Z]{8,}/B[0-9A-Z]{8,}/[0-9A-Za-z]{24}" + _NO_WORD_CHAR_AFTER)),
    # <id of the bot>:<35 characters in base64url>. Only a digit before the id glues it to something else: the URL of
    # the Bot API writes "bot" right before it (api.telegram.org/bot<id>:<token>/getMe).
    ("telegram_bot_token", re.compile(r"(?<![0-9])[0-9]{8,12}:[0-9A-Za-z_-]{35}" + _NO_KEY_CHAR_AFTER)),
]

# UTF-32 first: the UTF-32 LE BOM (FF FE 00 00) starts with the UTF-16 LE BOM (FF FE).
_BOM_CODECS = (
    (codecs.BOM_UTF32_LE, "utf-32"),
    (codecs.BOM_UTF32_BE, "utf-32"),
    (codecs.BOM_UTF16_LE, "utf-16"),
    (codecs.BOM_UTF16_BE, "utf-16"),
)


class GateError(Exception):
    """The gate could not look: it exits with an error, never with a warning and code 0."""


@dataclass(frozen=True)
class Finding:
    path: str
    kind: str
    message: str

    def __str__(self) -> str:
        return f"{self.path}: {self.message}"


@dataclass
class ScanResult:
    findings: list[Finding] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)  # unreadable file: the gate did not look
    scanned: list[str] = field(default_factory=list)  # content actually read and scanned
    skipped: list[str] = field(default_factory=list)  # listed by git, no regular file on disk


def verdict(result: ScanResult) -> int:
    """Exit code of a scan. 2: the gate did not look (an unreadable file, or not a single file scanned and
    nothing found: git lists paths but none is on disk, as in a sparse checkout). 1: findings. 0: clean."""
    if result.errors or (not result.scanned and not result.findings):
        return 2
    return 1 if result.findings else 0


def match_patterns(text: str) -> list[str]:
    return [name for name, pat in SECRET_PATTERNS if pat.search(text)]


def scan_text(text: str, rel_path: str) -> list[str]:
    return [f"{rel_path}: matched {name}" for name in match_patterns(text)]


def decode_for_scan(raw: bytes) -> tuple[str, bool]:
    """Return (text to scan, is_binary). Nothing is skipped.

    Without NUL: tolerant UTF-8. With NUL and a valid UTF-16/32 BOM: it is text in that encoding.
    Otherwise Latin-1, which maps every byte, so ASCII markers inside binaries are still found.
    """
    if b"\x00" not in raw:
        return raw.decode("utf-8", errors="replace"), False
    for bom, codec in _BOM_CODECS:
        if raw.startswith(bom):
            try:
                return raw.decode(codec), False
            except UnicodeDecodeError:
                break
    return raw.decode("latin-1"), True


def _ls_files(root: Path, env: Mapping[str, str] | None, *args: str) -> bytes:
    cmd = ["git", "-C", str(root), "ls-files", "-z", *args]
    try:
        res = subprocess.run(cmd, check=False, capture_output=True, env=None if env is None else dict(env))
    except OSError as exc:
        raise GateError(f"não consegui executar o git: {exc}") from exc
    if res.returncode != 0:
        detail = res.stderr.decode("utf-8", errors="replace").strip()
        raise GateError(f"git ls-files falhou (código {res.returncode}): {detail}")
    return res.stdout


def list_files(root: Path, env: Mapping[str, str] | None = None) -> list[str]:
    out = _ls_files(root, env, "--cached", "--others", "--exclude-standard")
    names = sorted({os.fsdecode(raw) for raw in out.split(b"\0") if raw})
    if not names:
        raise GateError("git ls-files listou 0 arquivos")
    return names


def list_gitlinks(root: Path, env: Mapping[str, str] | None = None) -> frozenset[str]:
    """The paths the index records as gitlinks (mode 160000): submodules, of which git holds only a commit id."""
    links: set[str] = set()
    for raw in _ls_files(root, env, "--stage").split(b"\0"):
        meta, _, name = raw.partition(b"\t")  # "<mode> <object> <stage>\t<path>"
        if meta.split(b" ")[0] == b"160000":
            links.add(os.fsdecode(name))
    return frozenset(links)


def read_bytes(path: Path) -> bytes:
    return path.read_bytes()


def scan_repo(
    root: Path,
    env: Mapping[str, str] | None = None,
    binary_allowlist: frozenset[str] = BINARY_ALLOWLIST,
    read_file: Callable[[Path], bytes] = read_bytes,
) -> ScanResult:
    """Check the files git lists under `root`: forbidden extension first, then content. Used by main()
    and by --selftest alike."""
    result = ScanResult()
    gitlinks = list_gitlinks(root, env)
    for rel in list_files(root, env):
        name = Path(rel).name.lower()
        ext = next((e for e in FORBIDDEN_EXTENSIONS if name.endswith(e)), None)
        if ext:
            result.findings.append(
                Finding(rel, "forbidden_extension", f"forbidden key extension {ext}: chaves e keystores não entram no repositório")
            )
            continue
        path = root / rel
        # git lists a directory only for a submodule or for a repository nested in the tree (never for a plain
        # folder), and a symlink to a folder is listed as the link, which is_dir( ) would also call a directory.
        if rel in gitlinks or (path.is_dir() and not path.is_symlink()):
            result.errors.append(
                f"{rel}: submódulo ou repositório aninhado (gitlink): o conteúdo dele nunca é varrido aqui; "
                f"rode `scan_secrets.py --root {rel}` dentro dele ou tire-o do repositório"
            )
            continue
        try:
            if not path.is_file():
                result.skipped.append(rel)
                continue
            raw = read_file(path)
        except OSError as exc:
            result.errors.append(f"{rel}: arquivo ilegível ({exc.strerror or exc})")
            continue
        text, is_binary = decode_for_scan(raw)
        result.scanned.append(rel)
        for name in match_patterns(text):
            result.findings.append(Finding(rel, name, f"matched {name}"))
        if is_binary and rel not in binary_allowlist:
            result.findings.append(
                Finding(rel, "binary_not_allowlisted", "arquivo binário (byte NUL) fora da allowlist: se for legítimo, liste o caminho em BINARY_ALLOWLIST (tools/scan_secrets.py)")
            )
    return result


# --- selftest ---------------------------------------------------------------------------------

# Built by concatenation so that this source never contains a complete marker (the scan reads it).
_PEM = ("-----BEGIN " + "EC PRIVATE KEY-----\nMHcCAQEEIA==\n").encode()

_TEXT_MUTANTS: list[tuple[str, str, str]] = [
    ("pem_key", "-----BEGIN " + "EC PRIVATE KEY-----", "private_key_pem"),
    ("openssh_key", "-----BEGIN " + "OPENSSH PRIVATE KEY-----", "private_key_pem"),
    ("rsa_key", "-----BEGIN " + "RSA PRIVATE KEY-----", "private_key_pem"),
    ("pgp_key", "-----BEGIN " + "PGP PRIVATE KEY BLOCK-----", "private_key_pem"),
    ("gh_pat", "ghp_" + "A" * 36, "github_token"),
    ("gh_oauth", "gho_" + "A" * 36, "github_token"),
    ("gh_user", "ghu_" + "A" * 36, "github_token"),
    ("gh_server", "ghs_" + "A" * 36, "github_token"),
    ("gh_refresh", "ghr_" + "A" * 36, "github_token"),
    ("gh_pat_after_accent", "é" + "ghp_" + "A" * 36, "github_token"),
    ("gh_fine", "github_pat_" + "B" * 24, "github_pat"),
    ("gh_fine_after_accent", "é" + "github_pat_" + "B" * 24, "github_pat"),
    ("aws_key", "AKIA" + "1234567890ABCDEF", "aws_access_key"),
    # ASIA is the prefix of a temporary (STS) credential: as much a secret as AKIA.
    ("aws_temporary_key", "ASIA" + "1234567890ABCDEF", "aws_access_key"),
    ("aws_temporary_key_in_assignment", "AWS_ACCESS_KEY_ID=ASIA" + "1234567890ABCDEF\n", "aws_access_key"),
    ("slack", "xoxb-" + "123456789012", "slack_token"),
    ("slack_app", "xoxa-" + "123456789012", "slack_token"),
    ("slack_user", "xoxp-" + "123456789012", "slack_token"),
    ("slack_refresh", "xoxr-" + "123456789012", "slack_token"),
    ("slack_session", "xoxs-" + "123456789012", "slack_token"),
    ("slack_after_accent", "é" + "xoxb-" + "123456789012", "slack_token"),
    ("google_api_key", "AIza" + "C" * 35, "google_api_key"),
    # One key in 64 ends in "-": \b needs a word character on one side, and "-" followed by the end of the text or
    # by a space has none, so the old pattern did not see these two.
    ("google_api_key_ending_in_dash", "AIza" + "C" * 34 + "-", "google_api_key"),
    ("google_api_key_ending_in_dash_then_space", "key: AIza" + "C" * 34 + "- fim", "google_api_key"),
    # A "-" before the key is a separator, as it was for the \b this pattern replaced: a lookbehind over the whole
    # alphabet of the key (which has "-") stopped seeing a key that follows one, as in api-key-AIza...
    ("google_api_key_after_a_hyphen", "api-key-AIza" + "C" * 35, "google_api_key"),
    ("jwt", "eyJ" + "hbGciOiJIUzI1" + "." + "eyJzdWIiOiIx" + "." + "SflKxwRJSMeK", "jwt_token"),
    ("jwt_after_accent", "é" + "eyJ" + "hbGciOiJIUzI1" + "." + "eyJzdWIiOiIx" + "." + "SflKxwRJSMeK", "jwt_token"),
    ("anthropic_key", "sk-ant-" + "D" * 24, "anthropic_api_key"),
    ("anthropic_key_after_accent", "é" + "sk-ant-" + "D" * 24, "anthropic_api_key"),
    # Vendors that mark their tokens with a prefix of their own. Length and alphabet of each are the ones in the public
    # rules of gitleaks (config/gitleaks.toml), read on 2026-12-09.
    ("stripe_live_secret_key", "sk_live_" + "A" * 24, "stripe_live_key"),
    ("stripe_live_restricted_key", "rk_live_" + "B" * 24, "stripe_live_key"),
    # The format in use today is longer than the old 24 characters (gitleaks accepts 99 after the prefix): open tail.
    ("stripe_live_key_of_the_long_format", "sk_live_51" + "C" * 97, "stripe_live_key"),
    ("openai_project_key", "sk-proj-" + "D" * 40, "openai_api_key"),
    ("openai_service_account_key", "sk-svcacct-" + "E" * 40, "openai_api_key"),
    ("openai_admin_key", "sk-admin-" + "F" * 40, "openai_api_key"),
    # The tail of these keys is base64url: "-" and "_" belong to it.
    ("openai_project_key_with_hyphen_and_underscore", "sk-proj-" + "G" * 20 + "-_" + "H" * 20, "openai_api_key"),
    ("openai_legacy_key", "sk-" + "I" * 48, "openai_legacy_api_key"),
    ("openai_legacy_key_with_its_marker", "sk-" + "J" * 20 + "T3BlbkFJ" + "K" * 20, "openai_legacy_api_key"),
    # sk-ant- stays the Anthropic key alone, with 48 characters after the prefix as well: "ant-" breaks the run of
    # alphanumerics that the legacy OpenAI key needs right after "sk-".
    ("anthropic_key_with_48_characters", "sk-ant-" + "D" * 48, "anthropic_api_key"),
    ("anthropic_key_of_the_real_shape", "sk-ant-api03-" + "D" * 40 + "-_" + "D" * 40, "anthropic_api_key"),
    ("npm_token", "npm_" + "L" * 36, "npm_token"),
    ("gitlab_personal_access_token", "glpat-" + "M" * 20, "gitlab_pat"),
    ("gitlab_personal_access_token_with_hyphen", "glpat-" + "M" * 9 + "-" + "N" * 10, "gitlab_pat"),
    ("sendgrid_key", "SG." + "O" * 22 + "." + "P" * 43, "sendgrid_api_key"),
    # "-" is in the alphabet of a SendGrid key and of a Telegram token, so a key that ends in it and is followed by a
    # space has no \b, as it was with the Google key.
    ("sendgrid_key_ending_in_dash_then_space", "key: SG." + "O" * 22 + "." + "P" * 42 + "- fim", "sendgrid_api_key"),
    ("slack_webhook", "https://hooks.slack.com/services/" + "T" + "0" * 8 + "/B" + "0" * 8 + "/" + "Q" * 24, "slack_webhook"),
    ("telegram_bot_token", "123456789" + ":" + "R" * 35, "telegram_bot_token"),
    # The URL of the Bot API glues "bot" to the id: a letter before the digits is no reason to look away.
    ("telegram_bot_token_in_the_bot_api_url", "https://api.telegram.org/bot" + "123456789" + ":" + "R" * 35 + "/getMe", "telegram_bot_token"),
    ("telegram_bot_token_ending_in_dash_then_space", "TOKEN=" + "123456789" + ":" + "R" * 34 + "- fim", "telegram_bot_token"),
]

_TEXT_CONTROLS: list[tuple[str, str]] = [
    ("texto comum", "nada a esconder aqui\n"),
    ("chave publica PEM", "-----BEGIN " + "PUBLIC KEY-----"),
    ("certificado PEM", "-----BEGIN " + "CERTIFICATE-----"),
    ("identificador com prefixo ghs_ (sublinhados, só 26 caracteres)", "ghs_connection_timeout_seconds"),
    ("ghp_ com 35 caracteres (o token real tem 36)", "ghp_" + "A" * 35),
    ("chave Google curta demais (38 caracteres)", "AIza" + "C" * 34),
    ("chave Google longa demais (40 caracteres)", "AIza" + "C" * 36),
    ("chave Google com 40 caracteres, o último um hífen", "AIza" + "C" * 35 + "-"),
    ("chave Google colada ao fim de um identificador", "xAIza" + "C" * 35),
    ("chave Google colada a um sublinhado", "_AIza" + "C" * 35),
    ("chave AWS curta demais (15 caracteres depois do prefixo)", "ASIA" + "1234567890ABCDE"),
    ("chave AWS com um caractere a mais", "ASIA" + "1234567890ABCDEF" + "G"),
    ("chave AWS colada ao fim de um identificador", "xASIA" + "1234567890ABCDEF"),
    # Um negativo parecido para cada formato de fornecedor: o tamanho a menos, um caractere do alfabeto a mais e o colado.
    ("chave Stripe live com 23 caracteres (a real tem 24 ou mais)", "sk_live_" + "A" * 23),
    ("chave Stripe de teste (sk_test_): não é segredo de produção", "sk_test_" + "A" * 24),
    ("chave Stripe publicável (pk_live_): pública por desenho", "pk_live_" + "A" * 24),
    ("chave Stripe colada ao fim de um identificador", "disk_live_" + "A" * 24),
    ("chave OpenAI de projeto com 19 caracteres (o mínimo é 20)", "sk-proj-" + "D" * 19),
    ("sk-project- não é o prefixo sk-proj-", "sk-project-" + "D" * 40),
    ("chave OpenAI de projeto colada ao fim de um identificador", "task-proj-" + "D" * 40),
    ("chave OpenAI legada com 47 caracteres (a real tem 48)", "sk-" + "I" * 47),
    ("chave OpenAI legada com 49 caracteres (um 49º do alfabeto não é chave)", "sk-" + "I" * 49),
    ("chave OpenAI legada colada ao fim de um identificador", "task-" + "I" * 48),
    ("token npm com 35 caracteres (o real tem 36)", "npm_" + "L" * 35),
    ("token npm com 37 caracteres (um 37º do alfabeto não é token)", "npm_" + "L" * 37),
    ("variável de ambiente do npm", "npm_config_user_agent=npm/10"),
    ("identificador do npm com sublinhados e 36 caracteres depois do prefixo (o alfabeto do token não tem sublinhado)", "npm_config_" + "a" * 14 + "_" + "b" * 14),
    ("token npm colado ao fim de um identificador", "xnpm_" + "L" * 36),
    ("glpat- com 19 caracteres (o mínimo é 20)", "glpat-" + "M" * 19),
    ("glpat- colado ao fim de um identificador", "xglpat-" + "M" * 20),
    ("chave SendGrid com 21 caracteres no primeiro trecho (o real tem 22)", "SG." + "O" * 21 + "." + "P" * 43),
    ("chave SendGrid com 42 caracteres no segundo trecho (o real tem 43)", "SG." + "O" * 22 + "." + "P" * 42),
    ("chave SendGrid com 44 caracteres no segundo trecho (um 44º do alfabeto não é chave)", "SG." + "O" * 22 + "." + "P" * 44),
    ("chave SendGrid colada ao fim de um identificador", "MSG." + "O" * 22 + "." + "P" * 43),
    ("webhook do Slack com 23 caracteres no segredo (o real tem 24)", "https://hooks.slack.com/services/" + "T" + "0" * 8 + "/B" + "0" * 8 + "/" + "Q" * 23),
    ("webhook do Slack com 25 caracteres no segredo (um 25º do alfabeto não é segredo)", "https://hooks.slack.com/services/" + "T" + "0" * 8 + "/B" + "0" * 8 + "/" + "Q" * 25),
    ("webhook do Slack de documentação, com os três trechos curtos", "https://hooks.slack.com/services/T/B/X"),
    ("webhook do Slack com os ids curtos demais (T e B seguidos de 4 caracteres) e o segredo inteiro", "https://hooks.slack.com/services/" + "T" + "0" * 4 + "/B" + "0" * 4 + "/" + "Q" * 24),
    ("token do Telegram com 34 caracteres depois dos dois-pontos (o real tem 35)", "123456789" + ":" + "R" * 34),
    ("token do Telegram com 36 caracteres depois dos dois-pontos (um 36º do alfabeto não é token)", "123456789" + ":" + "R" * 36),
    ("token do Telegram com 7 dígitos (o id do bot tem 8 ou mais)", "1234567" + ":" + "R" * 35),
    ("token do Telegram com 13 dígitos (o id do bot tem no máximo 12)", "1234567890123" + ":" + "R" * 35),
    ("exemplo da documentação do Telegram", "123456:ABC-DEF1234ghIkl-zyx57W2v1u123ew11"),
    # Os limites que o portão tem de propósito e que AGENTS.md e SECURITY.md listam: os testes e a documentação usam
    # senhas de exemplo, então um padrão genérico de senha reprovaria o repositório. Se um destes passar a acusar, a
    # lista desses documentos deixou de valer.
    ("limite documentado: senha em atribuição", 'password = "exemplo-de-senha"'),
    ("limite documentado: credencial em URL", "https://usuario:exemplo-de-senha@host.exemplo/"),
    ("limite documentado: segredo AWS sem o id da chave", "aws_secret_access_key = " + "wJalrXUtnFEMI/K7MDENG/bPxRfiCY" + "EXAMPLEKEY"),
]

# name -> (content, tracked). Untracked ones are NOT `git add`ed; ignored.txt is also in .gitignore.
_FIXTURE: dict[str, tuple[bytes, bool]] = {
    ".gitignore": (b"ignored.txt\n", True),
    "clean.txt": (b"nada a esconder\n", True),
    "k.p8": (b"p8", True),
    "k.key": (b"key", True),
    "k.p12": (b"p12", True),
    "k.pfx": (b"pfx", True),
    "k.jks": (b"keystore", True),
    "k.der": (b"der", True),
    ".keystore": (b"keystore do keytool", True),
    "monkey": (b"nome termina em key, mas sem ponto\n", True),
    "key.pem": (_PEM, True),
    "bin.dat": (b"cabecalho\x00" + _PEM, True),
    "ec.bin": (bytes.fromhex("30770201010420") + bytes(32) + bytes.fromhex("a00a06082a8648ce3d030107"), True),
    "u16.txt": (_PEM.decode().encode("utf-16"), True),
    "u16ok.txt": ("texto limpo em UTF-16\n".encode("utf-16"), True),
    "allowed.bin": (b"\x00" + _PEM, True),
    "gone.txt": (b"vai sumir da arvore", True),
    "leak.txt": (_PEM, False),
    "ignored.txt": (_PEM, False),
}
_FIXTURE_ALLOWLIST = frozenset({"allowed.bin"})
_FIXTURE_FINDINGS = {
    ("k.p8", "forbidden_extension"),
    ("k.key", "forbidden_extension"),
    ("k.p12", "forbidden_extension"),
    ("k.pfx", "forbidden_extension"),
    ("k.jks", "forbidden_extension"),
    ("k.der", "forbidden_extension"),
    (".keystore", "forbidden_extension"),
    ("key.pem", "private_key_pem"),
    ("bin.dat", "private_key_pem"),
    ("bin.dat", "binary_not_allowlisted"),
    ("ec.bin", "binary_not_allowlisted"),
    ("u16.txt", "private_key_pem"),
    ("leak.txt", "private_key_pem"),
    ("allowed.bin", "private_key_pem"),
}
_FIXTURE_SCANNED = {
    ".gitignore",
    "clean.txt",
    "monkey",
    "key.pem",
    "bin.dat",
    "ec.bin",
    "u16.txt",
    "u16ok.txt",
    "allowed.bin",
    "leak.txt",
}


def isolated_git_env(home: Path) -> dict[str, str]:
    """Environment for the throwaway repository.

    GIT_* variables are dropped: under a git hook GIT_DIR/GIT_INDEX_FILE would point the selftest's
    `git add` at the real repository. HOME and the global/system config are replaced so that the
    user's global ignore file cannot change what `--exclude-standard` lists.
    """
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(
        HOME=str(home),
        XDG_CONFIG_HOME=str(home / "xdg"),
        GIT_CONFIG_NOSYSTEM="1",
        GIT_CONFIG_GLOBAL=os.devnull,
    )
    return env


def run_git(repo: Path, env: Mapping[str, str], *args: str) -> None:
    try:
        subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, env=dict(env))
    except subprocess.CalledProcessError as exc:
        detail = exc.stderr.decode("utf-8", errors="replace").strip()
        raise GateError(f"git {' '.join(args)} falhou no repositório temporário do selftest: {detail}") from exc
    except OSError as exc:
        raise GateError(f"não consegui executar o git no selftest: {exc}") from exc


def build_repo(
    repo: Path,
    env: Mapping[str, str],
    files: Mapping[str, tuple[bytes, bool]],
    deleted: Collection[str] = (),
    gitlinks: Collection[str] = (),
) -> None:
    """A git repository with `files` (name -> (content, tracked)); `deleted` ones are removed from the tree.

    `gitlinks` are recorded in the index as what `git submodule add` records (mode 160000, a commit id): git holds
    no content for them, and nothing is written to the disk.
    """
    repo.mkdir()
    run_git(repo, env, "-c", "init.defaultBranch=main", "init", "-q")
    for name, (content, _) in files.items():
        (repo / name).write_bytes(content)
    tracked = [name for name, (_, is_tracked) in files.items() if is_tracked]
    if tracked:
        run_git(repo, env, "add", "-f", "--", *tracked)
    for name in deleted:
        (repo / name).unlink()  # tracked and deleted from the tree: listed by git, but not on disk
    for name in gitlinks:
        run_git(repo, env, "update-index", "--add", "--cacheinfo", f"160000,{'1' * 40},{name}")


def failing_reader(bad_name: str) -> Callable[[Path], bytes]:
    def read(path: Path) -> bytes:
        if path.name == bad_name:
            raise PermissionError(errno.EACCES, "Permission denied", str(path))
        return path.read_bytes()

    return read


def run_selftest() -> tuple[int, list[str]]:
    """Return (checks run, failures). Raises GateError if the throwaway repository cannot be built."""
    failures: list[str] = []
    total = 0

    def check(ok: bool, description: str) -> None:
        nonlocal total
        total += 1
        if not ok:
            failures.append(description)

    def expect_gate_error(description: str, call: Callable[[], object], needle: str) -> None:
        # `needle` identifies the branch that must raise (git failure, empty list, git missing).
        try:
            call()
        except GateError as exc:
            check(needle in str(exc), f"{description}: erro de outra causa ({exc})")
        else:
            check(False, f"{description}: o portão deveria sair com erro e seguiu adiante")

    for ext in FORBIDDEN_EXTENSIONS:
        check(any(name.endswith(ext) for name in _FIXTURE), f"extensão proibida sem fixture no selftest: {ext}")
    for label, payload, expected in _TEXT_MUTANTS:
        check(match_patterns(payload) == [expected], f"mutante de texto escapou: {label}")
    for label, payload in _TEXT_CONTROLS:
        check(scan_text(payload, f"<controle:{label}>") == [], f"controle negativo acusou segredo: {label}")

    with tempfile.TemporaryDirectory(prefix="scan_secrets_selftest_") as tmp_name:
        tmp = Path(tmp_name)
        env = isolated_git_env(tmp)
        repo = tmp / "repo"
        build_repo(repo, env, _FIXTURE, deleted=["gone.txt"])

        result = scan_repo(repo, env, binary_allowlist=_FIXTURE_ALLOWLIST)
        found = {(f.path, f.kind) for f in result.findings}
        check(found == _FIXTURE_FINDINGS, f"achados do repositório temporário diferem: faltam {sorted(_FIXTURE_FINDINGS - found)}, sobram {sorted(found - _FIXTURE_FINDINGS)}")
        check(len(result.findings) == len(found), "achado duplicado no repositório temporário")
        remedy = [f.message for f in result.findings if f.kind == "binary_not_allowlisted"]
        check(bool(remedy) and all("BINARY_ALLOWLIST" in m for m in remedy), "o achado de binário não diz como aceitar um binário legítimo (BINARY_ALLOWLIST)")
        check(set(result.scanned) == _FIXTURE_SCANNED, f"arquivos varridos diferem: {sorted(set(result.scanned) ^ _FIXTURE_SCANNED)}")
        check(result.skipped == ["gone.txt"], f"caminho sem arquivo no disco mal classificado: {result.skipped}")
        check(result.errors == [], f"erro inesperado de leitura: {result.errors}")
        check(verdict(result) == 1, f"com achados o veredito deveria ser 1, veio {verdict(result)}")

        broken = scan_repo(repo, env, _FIXTURE_ALLOWLIST, read_file=failing_reader("clean.txt"))
        check(len(broken.errors) == 1 and "clean.txt" in broken.errors[0], "arquivo ilegível não virou erro")
        check("clean.txt" not in broken.scanned, "arquivo ilegível contado como varrido")
        check(verdict(broken) == 2, f"arquivo ilegível deveria dar veredito 2, veio {verdict(broken)}")

        # A clean repository passes (0); a listing whose files are all absent from the disk (what
        # `git sparse-checkout set /nonexistent/` does) scans nothing and must NOT pass (2).
        tidy = tmp / "tidy"
        build_repo(tidy, env, {"ok.txt": (b"nada a esconder\n", True), "ignorado.txt": (_PEM, False), ".gitignore": (b"ignorado.txt\n", True)})
        clean_result = scan_repo(tidy, env)
        check(clean_result.findings == [] and sorted(clean_result.scanned) == [".gitignore", "ok.txt"], "repositório limpo deveria varrer 2 arquivos e não achar nada")
        check(verdict(clean_result) == 0, f"repositório limpo deveria dar veredito 0, veio {verdict(clean_result)}")
        hollow = tmp / "hollow"
        build_repo(hollow, env, {"a.txt": (b"a\n", True), "b.txt": (b"b\n", True)}, deleted=["a.txt", "b.txt"])
        hollow_result = scan_repo(hollow, env)
        check(hollow_result.scanned == [] and hollow_result.skipped == ["a.txt", "b.txt"], "listagem sem nenhum arquivo no disco mal classificada")
        check(verdict(hollow_result) == 2, f"0 arquivos varridos deveria dar veredito 2, veio {verdict(hollow_result)}")

        # The whole script, as CI runs it: the exit code and the message are what a pipeline sees.
        def script(root: Path) -> subprocess.CompletedProcess[str]:
            cmd = [sys.executable, str(Path(__file__).resolve()), "--root", str(root)]
            return subprocess.run(cmd, check=False, capture_output=True, text=True, env=env)

        # A submodule (gitlink) has no content in this repository: it is never scanned, so the gate must not call the
        # repository clean. It used to be listed as "skipped", with a NOTA, and the run ended 0.
        linked = tmp / "linked"
        build_repo(linked, env, {"ok.txt": (b"nada a esconder\n", True)}, gitlinks=["vendor/lib"])
        absent = scan_repo(linked, env)
        check(len(absent.errors) == 1 and "vendor/lib" in absent.errors[0], f"gitlink ausente do disco deveria virar erro: {absent.errors}")
        check("vendor/lib" not in absent.skipped, "gitlink não pode ficar só em 'skipped', onde o veredito o ignora")
        check(absent.scanned == ["ok.txt"] and absent.findings == [], f"o resto do repositório deveria seguir varrido: {absent.scanned}")
        check(verdict(absent) == 2, f"gitlink deveria dar veredito 2, veio {verdict(absent)}")
        res = script(linked)
        check(
            res.returncode == 2 and "vendor/lib" in res.stderr and "OK" not in res.stdout,
            f"script com submódulo: esperado código 2; veio {res.returncode}, saída {res.stdout!r} {res.stderr!r}",
        )
        (linked / "vendor" / "lib").mkdir(parents=True)  # a submodule directory that was never populated
        empty_dir = scan_repo(linked, env)
        check(len(empty_dir.errors) == 1 and "vendor/lib" in empty_dir.errors[0], f"gitlink com diretório vazio deveria virar erro: {empty_dir.errors}")
        run_git(linked, env, "init", "-q", "nested")  # a repository nested in the tree and not tracked: git lists only "nested/"
        nested = scan_repo(linked, env)
        check(sorted(e.split(":")[0] for e in nested.errors) == ["nested/", "vendor/lib"], f"repositório aninhado deveria virar erro: {nested.errors}")

        # Control: a symlink to a directory is a path git lists as a file (mode 120000), not a gitlink.
        linky = tmp / "linky"
        linky.mkdir()
        run_git(linky, env, "-c", "init.defaultBranch=main", "init", "-q")
        (linky / "real").mkdir()
        (linky / "real" / "a.txt").write_bytes(b"nada a esconder\n")
        (linky / "link").symlink_to("real")
        run_git(linky, env, "add", "--", "real/a.txt", "link")
        linky_result = scan_repo(linky, env)
        check(linky_result.errors == [] and linky_result.scanned == ["real/a.txt"], f"symlink para diretório não é gitlink: {linky_result.errors} {linky_result.scanned}")
        check(verdict(linky_result) == 0, f"symlink para diretório não deveria impedir o veredito 0, veio {verdict(linky_result)}")

        res = script(tidy)
        check(res.returncode == 0 and "OK: scan_secrets (2 arquivos varridos, 0 segredos)" in res.stdout, f"script em repositório limpo: código {res.returncode}, saída {res.stdout!r}")
        res = script(hollow)
        check(res.returncode == 2 and "0 arquivos varridos" in res.stderr and "OK" not in res.stdout, f"script sem nenhum arquivo no disco: esperado código 2; veio {res.returncode}, saída {res.stdout!r} {res.stderr!r}")
        res = script(repo)
        check(res.returncode == 1 and "SECRET FINDING: key.pem: matched private_key_pem" in res.stderr, f"script com segredo: esperado código 1; veio {res.returncode}, stderr {res.stderr!r}")

        nogit = tmp / "nogit"
        nogit.mkdir()
        no_git_env = {**env, "GIT_CEILING_DIRECTORIES": tmp_name}
        expect_gate_error("diretório fora de repositório git", lambda: scan_repo(nogit, no_git_env), "git ls-files falhou")
        empty = tmp / "empty"
        empty.mkdir()
        run_git(empty, env, "-c", "init.defaultBranch=main", "init", "-q")
        expect_gate_error("repositório sem arquivos", lambda: scan_repo(empty, env), "listou 0 arquivos")
        no_git_bin = {**env, "PATH": os.path.join(tmp_name, "sem-git")}
        expect_gate_error("git ausente do PATH", lambda: scan_repo(repo, no_git_bin), "não consegui executar o git")

    return total, failures


def main() -> int:
    parser = argparse.ArgumentParser(description="Scan tracked and untracked files for secrets")
    parser.add_argument("--selftest", action="store_true", help="Run mutation self-test before scanning")
    parser.add_argument("--root", type=Path, default=ROOT, help="Repository to scan (default: the one holding this script)")
    args = parser.parse_args()
    root = args.root.resolve()

    if args.selftest:
        try:
            checks, failures = run_selftest()
        except GateError as exc:
            print(f"FAIL: o selftest não conseguiu rodar: {exc}", file=sys.stderr, flush=True)
            return 2
        if failures:
            for failure in failures:
                print(f"FAIL: selftest scan_secrets: {failure}", file=sys.stderr, flush=True)
            print(f"FAIL: scan_secrets --selftest ({checks - len(failures)}/{checks} verificações)", file=sys.stderr, flush=True)
            return 1
        print(f"OK: scan_secrets --selftest ({checks}/{checks} mutantes e controles)", flush=True)

    try:
        result = scan_repo(root)
    except GateError as exc:
        print(f"FAIL: {exc}", file=sys.stderr, flush=True)
        return 2

    for finding in result.findings:
        print(f"SECRET FINDING: {finding}", file=sys.stderr, flush=True)
    for error in result.errors:
        print(f"FAIL: {error}", file=sys.stderr, flush=True)
    if result.skipped:
        listed = ", ".join(result.skipped[:10]) + (f" (e mais {len(result.skipped) - 10})" if len(result.skipped) > 10 else "")
        print(f"NOTA: {len(result.skipped)} caminho(s) listado(s) pelo git sem arquivo regular no disco, não varridos: {listed}", file=sys.stderr, flush=True)
    code = verdict(result)
    if code == 2 and not result.errors:
        print(
            f"FAIL: 0 arquivos varridos: o git lista {len(result.skipped)} caminho(s) e nenhum existe no disco "
            "(sparse-checkout? rode `git sparse-checkout disable`)",
            file=sys.stderr,
            flush=True,
        )
    if code:
        return code

    print(f"OK: scan_secrets ({len(result.scanned)} arquivos varridos, 0 segredos)", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
