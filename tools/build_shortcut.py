"""Genera il comando rapido "Musica su Echo" (solo macOS, serve il comando `shortcuts`).

    python3 tools/build_shortcut.py --url http://192.168.1.50:8765/play --token <API_TOKEN>
    open "Musica su Echo.shortcut"      # poi "Aggiungi comando rapido": arriva sull'iPhone via iCloud

Il file generato contiene il token: non condividerlo e non metterlo nel repository.

Il comando rapido:
1. fa POST /play con l'header X-API-Token;
2. se la risposta contiene "retry" (iPhone non visibile a Spotify) apre Spotify,
   aspetta 2 secondi e riprova;
3. mostra il campo "message" come notifica.
"""

from __future__ import annotations

import argparse
import plistlib
import subprocess
import sys
import tempfile
import uuid
from pathlib import Path


def _uuid() -> str:
    return str(uuid.uuid4()).upper()


def _text(value: str) -> dict:
    return {"Value": {"string": value}, "WFSerializationType": "WFTextTokenString"}


def _output(action_uuid: str, name: str) -> dict:
    return {"OutputUUID": action_uuid, "Type": "ActionOutput", "OutputName": name}


def _attachment(action_uuid: str, name: str) -> dict:
    return {"Value": _output(action_uuid, name), "WFSerializationType": "WFTextTokenAttachment"}


def _inline(action_uuid: str, name: str) -> dict:
    return {
        "Value": {"string": "￼", "attachmentsByRange": {"{0, 1}": _output(action_uuid, name)}},
        "WFSerializationType": "WFTextTokenString",
    }


def build(url: str, token: str) -> dict:
    def request(u: str) -> dict:
        return {
            "WFWorkflowActionIdentifier": "is.workflow.actions.downloadurl",
            "WFWorkflowActionParameters": {
                "UUID": u,
                "WFURL": url,
                "WFHTTPMethod": "POST",
                "ShowHeaders": True,
                "WFHTTPHeaders": {
                    "Value": {
                        "WFDictionaryFieldValueItems": [
                            {"WFItemType": 0, "WFKey": _text("X-API-Token"), "WFValue": _text(token)}
                        ]
                    },
                    "WFSerializationType": "WFDictionaryFieldValue",
                },
            },
        }

    def value(u: str, source: str, key: str) -> dict:
        return {
            "WFWorkflowActionIdentifier": "is.workflow.actions.getvalueforkey",
            "WFWorkflowActionParameters": {
                "UUID": u,
                "WFInput": _attachment(source, "Contents of URL"),
                "WFDictionaryKey": key,
            },
        }

    def notify(source: str) -> dict:
        return {
            "WFWorkflowActionIdentifier": "is.workflow.actions.notification",
            "WFWorkflowActionParameters": {
                "WFNotificationActionTitle": "Spotify",
                "WFNotificationActionBody": _inline(source, "Dictionary Value"),
                "WFNotificationActionSound": False,
            },
        }

    first, retry, second, msg2, msg1, group = (_uuid() for _ in range(6))
    retry_input = {"Type": "Variable", "Variable": _attachment(retry, "Dictionary Value")}

    def branch(mode: int, extra: dict | None = None) -> dict:
        params = {"GroupingIdentifier": group, "WFControlFlowMode": mode, **(extra or {})}
        return {"WFWorkflowActionIdentifier": "is.workflow.actions.conditional", "WFWorkflowActionParameters": params}

    actions = [
        request(first),
        value(retry, first, "retry"),
        # "ha un valore" (100): non serve confrontare un testo
        branch(0, {
            "WFCondition": 100,
            "WFInput": retry_input,
            "WFConditions": {
                "Value": {
                    "WFActionParameterFilterPrefix": 1,
                    "WFActionParameterFilterTemplates": [{"WFCondition": 100, "WFInput": retry_input}],
                },
                "WFSerializationType": "WFContentPredicateTableTemplate",
            },
        }),
        {
            "WFWorkflowActionIdentifier": "is.workflow.actions.openapp",
            "WFWorkflowActionParameters": {
                "WFAppIdentifier": "com.spotify.client",
                "WFSelectedApp": {"BundleIdentifier": "com.spotify.client", "Name": "Spotify"},
            },
        },
        {"WFWorkflowActionIdentifier": "is.workflow.actions.delay", "WFWorkflowActionParameters": {"WFDelayTime": 2}},
        request(second),
        value(msg2, second, "message"),
        notify(msg2),
        branch(1),
        value(msg1, first, "message"),
        notify(msg1),
        branch(2),
    ]
    return {
        "WFWorkflowActions": actions,
        "WFWorkflowClientVersion": "2607.0.2",
        "WFWorkflowMinimumClientVersion": 900,
        "WFWorkflowMinimumClientVersionString": "900",
        "WFWorkflowIcon": {"WFWorkflowIconStartColor": 4292093695, "WFWorkflowIconGlyphNumber": 59511},
        "WFWorkflowImportQuestions": [],
        "WFWorkflowInputContentItemClasses": [],
        "WFWorkflowOutputContentItemClasses": [],
        "WFWorkflowTypes": [],
        "WFWorkflowHasShortcutInputVariables": False,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--url", required=True, help="es. http://192.168.1.50:8765/play")
    parser.add_argument("--token", required=True, help="API_TOKEN del file .env sul Raspberry")
    parser.add_argument("--out", default="Musica su Echo.shortcut")
    args = parser.parse_args()

    with tempfile.TemporaryDirectory() as tmp:
        unsigned = Path(tmp) / "unsigned.shortcut"
        with unsigned.open("wb") as fh:
            plistlib.dump(build(args.url, args.token), fh, fmt=plistlib.FMT_BINARY)
        result = subprocess.run(
            ["shortcuts", "sign", "-m", "people-who-know-me", "-i", str(unsigned), "-o", args.out],
            capture_output=True,
            text=True,
        )
    if result.returncode != 0:
        sys.exit(f"Firma fallita: {result.stderr.strip() or result.stdout.strip()}")
    print(f"Creato {args.out}. Aprilo per aggiungerlo a Comandi Rapidi.")


if __name__ == "__main__":
    main()
