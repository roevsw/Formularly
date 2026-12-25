"""Independent checks for the deferred uninstall-data custom action.

The assertions here come from the Windows Installer documentation and from
the deletion behaviour itself; they do not call the package validator unless a
test is specifically checking that validator's output.  The module covers:

* the action flags (deferred, impersonated user context), the source of the
  action code, and the sequence position relative to RemoveFiles;
* how the data reaches the deferred action (formatted command line for an
  executable, CustomActionData for a DLL or script action);
* keep, remove and upgrade transactions in a model of script generation and
  script execution;
* the script-based uninstaller's folder list and error wording.
"""

from __future__ import annotations

import hashlib
import inspect
import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
WIN = ROOT / "scripts" / "windows"
UNINSTALL = WIN / "uninstall.ps1"
COMMON = WIN / "common.ps1"
if str(WIN) not in sys.path:
    sys.path.insert(0, str(WIN))
if str(WIN / "tests") not in sys.path:
    sys.path.insert(0, str(WIN / "tests"))
import build_msi  # noqa: E402
import msi_format  # noqa: E402
import msi_execution_model as model  # noqa: E402

ACTION = "FormularlyRemoveData"
FOLDERS = ("ole", "runtime", "certificates")
PE_FIXTURE = b"MZ" + bytes(range(1, 200))


def pe_executable(machine=0x8664, subsystem=2, marker=b"formularly executable fixture", magic=0x20B):
    """Build a minimal Windows PE image for the MSI payload fixtures."""
    dos = bytearray(0x40)
    dos[0:2] = b"MZ"
    struct.pack_into("<I", dos, 0x3C, 0x40)
    coff = struct.pack("<4sHHIIIHH", b"PE\x00\x00", machine, 1, 0, 0, 0, 0xF0, 0x0022)
    optional = bytearray(0xF0)
    struct.pack_into("<H", optional, 0, magic)
    struct.pack_into("<H", optional, 68, subsystem)
    section = bytearray(40)
    section[0:5] = b".text"
    return bytes(dos) + coff + bytes(optional) + bytes(section) + marker


def find_pwsh():
    for candidate in (os.environ.get("FORMULARLY_PWSH"), shutil.which("pwsh"), shutil.which("powershell")):
        if candidate and Path(candidate).exists():
            return candidate
    local = Path.home() / ".local" / "bin" / "pwsh"
    if local.exists():
        return str(local)
    return None


PWSH = find_pwsh()


def ps_quote(text):
    return "'" + str(text).replace("'", "''") + "'"


def standard_rows(action_sequence=6500, condition='REMOVE="ALL" AND NOT UPGRADINGPRODUCTCODE', extra=None):
    rows = [
        {"Action": "CostFinalize", "Condition": None, "Sequence": 1000},
        {"Action": "InstallValidate", "Condition": None, "Sequence": 1400},
        {"Action": "InstallInitialize", "Condition": None, "Sequence": 1500},
        {"Action": "RemoveFiles", "Condition": None, "Sequence": 3500},
        {"Action": "RemoveFolders", "Condition": None, "Sequence": 3600},
        {"Action": "InstallFiles", "Condition": None, "Sequence": 4000},
        {"Action": "WriteRegistryValues", "Condition": None, "Sequence": 5000},
        {"Action": "InstallFinalize", "Condition": None, "Sequence": 6600},
    ]
    if action_sequence is not None:
        rows.append({"Action": ACTION, "Condition": condition, "Sequence": action_sequence})
    if extra:
        rows.extend(extra)
    return rows


def make_view(
    *,
    type_value=2 | model.FLAG_IN_SCRIPT,
    source="FormularlyRemoveData.exe",
    target='--root "[LocalAppDataFolder]Formularly" --remove',
    action_sequence=6500,
    condition='REMOVE="ALL" AND NOT UPGRADINGPRODUCTCODE',
    source_kind="binary",
    component_attributes=256,
    stream=PE_FIXTURE,
    binary_data=1,
    extra_actions=None,
    extra_sequence=None,
    ui_sequence=None,
    extra_properties=None,
    binary_rows=None,
    file_rows=None,
    component_rows=None,
    cab=None,
):
    custom_actions = [
        {"Action": ACTION, "Type": type_value, "Source": source, "Target": target},
    ]
    if extra_actions:
        custom_actions.extend(extra_actions)
    tables = {
        "Property": [{"Property": "SecureCustomProperties", "Value": ""}],
        "CustomAction": custom_actions,
        "InstallExecuteSequence": standard_rows(action_sequence, condition, extra_sequence),
        "InstallUISequence": ui_sequence if ui_sequence is not None else [
            {"Action": "ExecuteAction", "Condition": None, "Sequence": 1300},
        ],
        "Binary": binary_rows if binary_rows is not None else [{"Name": source, "Data": binary_data}],
        "File": file_rows if file_rows is not None else [],
        "Component": component_rows if component_rows is not None else [],
    }
    if extra_properties:
        for name, value in extra_properties.items():
            tables["Property"].append({"Property": name, "Value": value})
    streams = {"Binary." + source: stream} if source_kind == "binary" and stream is not None else {}
    return model.PackageView(tables=tables, streams=streams, cab=cab or {})


def error_codes(report):
    return [finding.code for finding in report["errors"]]


class ConditionAndFlagTests(unittest.TestCase):
    def test_action_type_bits(self):
        immediate = model.decode_action_type(5)
        self.assertEqual(immediate.execution, "immediate")
        self.assertTrue(immediate.impersonates)
        deferred_exe = model.decode_action_type(2 | 0x400)
        self.assertEqual(deferred_exe.execution, "deferred")
        self.assertTrue(deferred_exe.impersonates)
        self.assertFalse(deferred_exe.continue_on_error)
        system_exe = model.decode_action_type(2 | 0x400 | 0x800)
        self.assertEqual(system_exe.execution, "deferred")
        self.assertFalse(system_exe.impersonates)
        rollback = model.decode_action_type(1 | 0x400 | 0x100)
        self.assertEqual(rollback.execution, "rollback")
        commit = model.decode_action_type(1 | 0x400 | 0x200)
        self.assertEqual(commit.execution, "commit")
        self.assertTrue(model.decode_action_type(2 | 0x400 | 0x40).continue_on_error)

    def test_condition_syntax(self):
        props = {"REMOVE": "ALL", "UPGRADINGPRODUCTCODE": "", "UILevel": "4"}
        self.assertTrue(model.evaluate_condition('REMOVE="ALL" AND NOT UPGRADINGPRODUCTCODE', props))
        self.assertFalse(model.evaluate_condition('REMOVE="ALL" AND NOT UPGRADINGPRODUCTCODE',
                                                  dict(props, UPGRADINGPRODUCTCODE="{X}")))
        self.assertFalse(model.evaluate_condition('REMOVE="ALL"', dict(props, REMOVE="")))
        self.assertTrue(model.evaluate_condition("UILevel >= 4", props))
        self.assertFalse(model.evaluate_condition("UILevel = 2", props))
        self.assertTrue(model.evaluate_condition("NOT (REMOVE = \"ALL\" AND UILevel = 2)", props))
        # Property names and literal comparisons are case sensitive.
        self.assertFalse(model.evaluate_condition('REMOVE="all"', props))
        self.assertTrue(model.evaluate_condition('REMOVE~="all"', props))
        # A bare property is true when non-empty and not numeric zero.
        self.assertTrue(model.evaluate_condition("UILevel", props))
        self.assertFalse(model.evaluate_condition("SILENT", dict(props, SILENT="0")))
        self.assertTrue(model.evaluate_condition('NOT SILENT', props))
        self.assertTrue(model.evaluate_condition(None, props))


class SimulatorTimingTests(unittest.TestCase):
    def test_immediate_action_runs_before_the_script_removes_files(self):
        actions = [{"Action": ACTION, "Type": 5, "Source": "legacy.js", "Target": "Run"}]
        result = model.simulate_execute_sequence(
            standard_rows(), actions, {"REMOVE": "ALL", "UPGRADINGPRODUCTCODE": ""}
        )
        generation = result.event_names(phase="generation", kind="immediate-ca")
        self.assertIn(ACTION, generation)
        script_actions = result.event_names(phase="script")
        self.assertIn("RemoveFiles", script_actions)
        immediate_index = next(i for i, event in enumerate(result.events)
                               if event.phase == "generation" and event.action == ACTION)
        remove_files_index = next(i for i, event in enumerate(result.events)
                                  if event.phase == "script" and event.action == "RemoveFiles")
        self.assertLess(immediate_index, remove_files_index)

    def test_deferred_action_is_scripted_after_removefiles(self):
        actions = [{"Action": ACTION, "Type": 2 | 0x400, "Source": "helper.exe", "Target": "--remove"}]
        result = model.simulate_execute_sequence(
            standard_rows(), actions, {"REMOVE": "ALL", "UPGRADINGPRODUCTCODE": ""}
        )
        script_actions = result.event_names(phase="script")
        self.assertIn(ACTION, script_actions)
        self.assertLess(script_actions.index("RemoveFiles"), script_actions.index(ACTION))
        self.assertLess(script_actions.index("InstallFiles"), script_actions.index(ACTION))
        # The deferred action is queued, not executed while generating.
        self.assertNotIn(ACTION, result.event_names(phase="generation", kind="immediate-ca"))
        scheduled = result.scheduled_data[ACTION]
        self.assertEqual(scheduled["target"], "--remove")

    def test_deferred_action_skipped_on_install_and_upgrade(self):
        actions = [{"Action": ACTION, "Type": 2 | 0x400, "Source": "helper.exe", "Target": "--remove"}]
        install = model.simulate_execute_sequence(
            standard_rows(), actions, {"REMOVE": "", "UPGRADINGPRODUCTCODE": ""}
        )
        self.assertNotIn(ACTION, install.event_names())
        upgrade = model.simulate_execute_sequence(
            standard_rows(), actions, {"REMOVE": "ALL", "UPGRADINGPRODUCTCODE": "{OLD}"}
        )
        self.assertNotIn(ACTION, upgrade.event_names())

    def test_type51_property_is_captured_as_customactiondata(self):
        actions = [
            {"Action": "SetRemoveData", "Type": 51, "Source": ACTION,
             "Target": 'root=[LocalAppDataFolder]Formularly;mode=[FORMULARLY_MODE]'},
            {"Action": ACTION, "Type": 1 | 0x400, "Source": "helper.dll", "Target": "Remove"},
        ]
        rows = standard_rows(extra=[
            {"Action": "SetRemoveData", "Condition": None, "Sequence": 6400},
        ])
        result = model.simulate_execute_sequence(
            rows, actions,
            {"REMOVE": "ALL", "UPGRADINGPRODUCTCODE": "",
             "LocalAppDataFolder": "C:\\Users\\Example\\AppData\\Local\\",
             "FORMULARLY_MODE": "remove"},
        )
        self.assertEqual(
            result.scheduled_data[ACTION]["CustomActionData"],
            "root=C:\\Users\\Example\\AppData\\Local\\Formularly;mode=remove",
        )
        # An immediate DLL/EXE action is executed during generation, not queued.
        self.assertIn("SetRemoveData", result.event_names(phase="generation", kind="immediate-ca"))
        self.assertNotIn("SetRemoveData", result.event_names(phase="script"))

    def test_formatted_command_line_resolves_at_schedule_time(self):
        actions = [{"Action": ACTION, "Type": 2 | 0x400, "Source": "helper.exe",
                    "Target": '--root "[LocalAppDataFolder]Formularly" --mode "[FORMULARLY_MODE]"'}]
        result = model.simulate_execute_sequence(
            standard_rows(), actions,
            {"REMOVE": "ALL", "UPGRADINGPRODUCTCODE": "",
             "LocalAppDataFolder": "C:\\Users\\Example\\AppData\\Local\\",
             "FORMULARLY_MODE": "remove"},
        )
        self.assertEqual(
            result.scheduled_data[ACTION]["target"],
            '--root "C:\\Users\\Example\\AppData\\Local\\Formularly" --mode "remove"',
        )

    def _data_handler(self, state, recreate_on=("InstallFiles",)):
        def handler(event, result, _state):
            folders = state.setdefault("folders", set(FOLDERS))
            if event.action == ACTION and event.kind in ("immediate-ca", "deferred-ca"):
                payload = " ".join(result.scheduled_data.get(ACTION, {}).values()).lower()
                if event.kind == "immediate-ca":
                    payload = str(state.get("immediate_mode", "remove")).lower()
                if "keep" not in payload:
                    folders.clear()
            if event.phase == "script" and event.kind == "standard" and event.action in recreate_on:
                # The service or a test run creates the runtime folder while
                # the installation script is executing.
                folders.add("runtime")
        return handler

    def test_immediate_action_loses_the_folders_recreated_by_the_script(self):
        actions = [{"Action": ACTION, "Type": 5, "Source": "legacy.js", "Target": "Run"}]
        state = {}
        model.simulate_execute_sequence(
            standard_rows(), actions, {"REMOVE": "ALL", "UPGRADINGPRODUCTCODE": ""},
            handler=self._data_handler(state),
        )
        self.assertEqual(state["folders"], {"runtime"})

    def test_deferred_action_removes_the_folders_after_the_script_recreates_them(self):
        actions = [{"Action": ACTION, "Type": 2 | 0x400, "Source": "helper.exe",
                    "Target": '--root "[LocalAppDataFolder]Formularly" --remove'}]
        state = {}
        model.simulate_execute_sequence(
            standard_rows(), actions, {"REMOVE": "ALL", "UPGRADINGPRODUCTCODE": ""},
            handler=self._data_handler(state),
        )
        self.assertEqual(state["folders"], set())

    def test_deferred_keep_mode_leaves_every_folder(self):
        actions = [{"Action": ACTION, "Type": 2 | 0x400, "Source": "helper.exe",
                    "Target": '--root "[LocalAppDataFolder]Formularly" --keep'}]
        state = {}
        model.simulate_execute_sequence(
            standard_rows(), actions, {"REMOVE": "ALL", "UPGRADINGPRODUCTCODE": ""},
            handler=self._data_handler(state),
        )
        self.assertEqual(state["folders"], set(FOLDERS))

    def test_rollback_actions_run_in_reverse_order_on_failure(self):
        actions = [
            {"Action": "Backup", "Type": 1 | 0x400 | 0x100, "Source": "helper.dll", "Target": "Backup"},
            {"Action": ACTION, "Type": 1 | 0x400, "Source": "helper.dll", "Target": "Remove"},
            {"Action": "CommitDelete", "Type": 1 | 0x400 | 0x200, "Source": "helper.dll", "Target": "Commit"},
        ]
        rows = standard_rows(extra=[
            {"Action": "Backup", "Condition": None, "Sequence": 3400},
            {"Action": "CommitDelete", "Condition": None, "Sequence": 6550},
        ])
        result = model.simulate_execute_sequence(
            rows, actions, {"REMOVE": "ALL", "UPGRADINGPRODUCTCODE": ""},
            fail_script_action="InstallFiles",
        )
        self.assertEqual([event.action for event in result.rollback_script], ["Backup"])
        rollback_events = [event.action for event in result.events if event.phase == "rollback"]
        self.assertEqual(rollback_events, ["Backup"])
        self.assertNotIn("CommitDelete", [event.action for event in result.events if event.phase == "commit"])


class VerifierRuleTests(unittest.TestCase):
    def test_valid_deferred_executable_package_has_no_errors(self):
        report = model.verify_uninstall_data_action(make_view())
        self.assertEqual(error_codes(report), [])
        self.assertEqual(report["mechanism"], "target-command-line")
        self.assertTrue(report["info"].deferred)
        self.assertTrue(report["info"].impersonates)
        self.assertEqual(
            report["scheduled_data"]["target"],
            '--root "C:\\Users\\Example\\AppData\\Local\\Formularly" --remove',
        )
        self.assertEqual(report["scenario_results"]["install"], False)
        self.assertEqual(report["scenario_results"]["upgrade_removal"], False)

    def test_valid_deferred_dll_package_has_no_errors(self):
        view = make_view(
            type_value=1 | 0x400,
            source="FormularlyRemoveData.dll",
            target="RemoveFormularlyData",
            extra_actions=[{"Action": "SetRemoveData", "Type": 51, "Source": ACTION,
                            "Target": "root=[LocalAppDataFolder]Formularly;folders=ole,runtime,certificates;mode=[FORMULARLY_MODE]"}],
            extra_sequence=[{"Action": "SetRemoveData", "Condition": None, "Sequence": 6400}],
            extra_properties={"FORMULARLY_MODE": "remove"},
        )
        report = model.verify_uninstall_data_action(view, target_properties={"FORMULARLY_MODE": "remove"})
        self.assertEqual(error_codes(report), [])
        self.assertEqual(report["mechanism"], "CustomActionData")
        self.assertIn("LocalAppDataFolder", "".join(str(r.get("Target")) for r in report["setter_rows"]))
        self.assertEqual(
            report["scheduled_data"]["CustomActionData"],
            "root=C:\\Users\\Example\\AppData\\Local\\Formularly;folders=ole,runtime,certificates;mode=remove",
        )

    def test_immediate_action_is_rejected(self):
        report = model.verify_uninstall_data_action(
            make_view(type_value=5, source="legacy.js", target="RunRemove", source_kind="binary", stream=b"function x(){}")
        )
        self.assertIn("flags.immediate", error_codes(report))

    def test_system_context_action_is_rejected(self):
        report = model.verify_uninstall_data_action(
            make_view(type_value=2 | 0x400 | 0x800)
        )
        self.assertIn("flags.noimpersonate", error_codes(report))

    def test_rollback_only_action_is_rejected_as_the_main_action(self):
        report = model.verify_uninstall_data_action(
            make_view(type_value=2 | 0x400 | 0x100)
        )
        self.assertIn("flags.not_deferred", error_codes(report))

    def test_asynchronous_action_is_rejected(self):
        report = model.verify_uninstall_data_action(
            make_view(type_value=2 | 0x400 | 0x80)
        )
        self.assertIn("flags.async", error_codes(report))

    def test_sequence_before_removefiles_is_rejected(self):
        report = model.verify_uninstall_data_action(make_view(action_sequence=3400))
        self.assertIn("sequence.before_removefiles", error_codes(report))

    def test_sequence_outside_script_is_rejected(self):
        report = model.verify_uninstall_data_action(make_view(action_sequence=6700))
        self.assertIn("sequence.outside_script", error_codes(report))

    def test_deferred_action_in_ui_sequence_is_rejected(self):
        report = model.verify_uninstall_data_action(
            make_view(ui_sequence=[
                {"Action": ACTION, "Condition": None, "Sequence": 1300},
                {"Action": "ExecuteAction", "Condition": None, "Sequence": 1301},
            ])
        )
        self.assertIn("sequence.in_ui", error_codes(report))

    def test_missing_binary_stream_is_rejected(self):
        report = model.verify_uninstall_data_action(make_view(stream=b""))
        self.assertIn("source.stream_empty", error_codes(report))
        report = model.verify_uninstall_data_action(make_view(stream=None))
        self.assertIn("source.stream_missing", error_codes(report))

    def test_stream_cell_must_be_set(self):
        report = model.verify_uninstall_data_action(make_view(binary_data=0))
        self.assertIn("source.stream_cell", error_codes(report))

    def test_non_executable_binary_is_rejected(self):
        report = model.verify_uninstall_data_action(make_view(stream=b"function RemoveFormularlyData() {}"))
        self.assertIn("source.not_pe", error_codes(report))

    def test_type18_helper_removed_before_action_is_rejected(self):
        view = make_view(
            type_value=18 | 0x400,
            source="FileHelper",
            source_kind="file",
            target="--remove",
            binary_rows=[],
            file_rows=[{"File": "FileHelper", "Component_": "CmpHelper", "FileName": "helper.exe",
                        "FileSize": 100, "Version": None, "Language": None, "Attributes": 16384, "Sequence": 1}],
            component_rows=[{"Component": "CmpHelper", "ComponentId": "{1}", "Directory_": "INSTALLDIR",
                             "Attributes": 256, "Condition": None, "KeyPath": "FileHelper"}],
            cab={"FileHelper": PE_FIXTURE},
        )
        report = model.verify_uninstall_data_action(view)
        self.assertIn("source.type18_removed_before_action", error_codes(report))
        # A permanent component survives RemoveFiles; the action can use it.
        view.tables["Component"][0]["Attributes"] = 256 | 16
        report = model.verify_uninstall_data_action(view)
        self.assertNotIn("source.type18_removed_before_action", error_codes(report))

    def test_localappdata_without_formularly_segment_is_rejected(self):
        def view_with(target):
            return make_view(
                type_value=1 | 0x400,
                source="helper.dll",
                target="Remove",
                extra_actions=[{"Action": "SetRemoveData", "Type": 51, "Source": ACTION, "Target": target}],
                extra_sequence=[{"Action": "SetRemoveData", "Condition": None, "Sequence": 6400}],
            )

        report = model.verify_uninstall_data_action(view_with("base=[LocalAppDataFolder];ui=[UILevel]"))
        self.assertIn("data.no_formularly_segment", error_codes(report))
        report = model.verify_uninstall_data_action(view_with("base=[LocalAppDataFolder]Formularly;ui=[UILevel]"))
        self.assertNotIn("data.no_formularly_segment", error_codes(report))
        self.assertEqual(
            report["scheduled_data"]["CustomActionData"],
            "base=C:\\Users\\Example\\AppData\\Local\\Formularly;ui=4",
        )

    def test_condition_must_exclude_upgrades_and_installs(self):
        report = model.verify_uninstall_data_action(make_view(condition='REMOVE="ALL"'))
        self.assertIn("condition.upgrade", error_codes(report))
        report = model.verify_uninstall_data_action(make_view(condition="NOT UPGRADINGPRODUCTCODE"))
        self.assertIn("condition.install", error_codes(report))

    def test_condition_must_be_true_for_an_uninstall_that_removes(self):
        report = model.verify_uninstall_data_action(
            make_view(condition="NOT REMOVE AND UPGRADINGPRODUCTCODE")
        )
        codes = error_codes(report)
        self.assertIn("condition.uninstall", codes)

    def test_exe_action_cannot_use_customactiondata_token(self):
        report = model.verify_uninstall_data_action(
            make_view(target='--root "[CustomActionData]" --remove')
        )
        self.assertIn("data.exe_customactiondata", error_codes(report))

    def test_unresolved_property_in_target_is_rejected(self):
        report = model.verify_uninstall_data_action(
            make_view(target='--root "[LocalAppDataFolder]Formularly" --mode "[MISSING_PROPERTY]"')
        )
        self.assertIn("data.unresolved_target", error_codes(report))

    def test_dll_action_without_customactiondata_is_rejected(self):
        view = make_view(
            type_value=1 | 0x400, source="helper.dll", target="Remove",
        )
        report = model.verify_uninstall_data_action(view)
        self.assertIn("data.customactiondata_missing", error_codes(report))
        self.assertIn("data.no_setter", error_codes(report))

    def test_dll_setter_after_the_action_is_rejected(self):
        view = make_view(
            type_value=1 | 0x400, source="helper.dll", target="Remove",
            extra_actions=[{"Action": "SetRemoveData", "Type": 51, "Source": ACTION,
                            "Target": "root=[LocalAppDataFolder]Formularly"}],
            extra_sequence=[{"Action": "SetRemoveData", "Condition": None, "Sequence": 6550}],
        )
        report = model.verify_uninstall_data_action(view)
        self.assertIn("data.setter_after_action", error_codes(report))

    def test_setter_before_costfinalize_warns(self):
        view = make_view(
            type_value=1 | 0x400, source="helper.dll", target="Remove",
            extra_actions=[{"Action": "SetRemoveData", "Type": 51, "Source": ACTION,
                            "Target": "root=[LocalAppDataFolder]Formularly"}],
            extra_sequence=[{"Action": "SetRemoveData", "Condition": None, "Sequence": 900}],
        )
        report = model.verify_uninstall_data_action(view)
        self.assertIn("data.setter_before_costfinalize", [finding.code for finding in report["warnings"]])

    def test_missing_rollback_action_is_reported_as_warning(self):
        report = model.verify_uninstall_data_action(make_view())
        self.assertIn("rollback.missing", [finding.code for finding in report["warnings"]])
        view = make_view(extra_actions=[
            {"Action": "RestoreData", "Type": 1 | 0x400 | 0x100, "Source": "helper.dll", "Target": "Restore"},
        ], extra_sequence=[{"Action": "RestoreData", "Condition": None, "Sequence": 6400}])
        report = model.verify_uninstall_data_action(view)
        self.assertNotIn("rollback.missing", [finding.code for finding in report["warnings"]])


# ---------------------------------------------------------------------------
# Package-level checks and script-uninstaller parity
# ---------------------------------------------------------------------------


def make_msi_source(base: Path) -> Path:
    source = base / "source"
    version = build_msi.read_version(ROOT)
    core = source / "native" / "crates" / "formularly-core" / "src"
    core.mkdir(parents=True)
    (core / "lib.rs").write_text(
        'pub const PRODUCT_VERSION: &str = "' + version + '";\n', encoding="utf-8"
    )
    for relative, data in (
        ("app/index.html", "<!doctype html><title>Formularly</title>"),
        ("app/js/core/engine.js", "export const answer = 42;\n"),
        ("data/symbols.json", '{"symbols": []}\n'),
        ("office/word-addin/manifest.xml", "<OfficeApp/>\n"),
        ("examples/quadratic-formula.eqe", "eqe test payload\n"),
        ("LICENSE", "MIT License\n"),
        ("README.md", "# Formularly\n"),
        ("THIRD_PARTY_NOTICES.md", "Notices\n"),
    ):
        target = source / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(data, encoding="utf-8")
    shutil.copytree(WIN, source / "scripts" / "windows", ignore=shutil.ignore_patterns("tests", "__pycache__"))
    return source


def build_fixture_package(base: Path, source: Path, binary: Path, desktop: Path):
    version = build_msi.read_version(ROOT)
    kwargs = dict(
        source_root=source,
        binary=binary,
        desktop_binary=desktop,
        version=version,
    )
    signature = inspect.signature(build_msi.build_package)
    for name, parameter in signature.parameters.items():
        if name in kwargs:
            continue
        lowered = name.lower()
        if "remove_data" in lowered or "helper" in lowered or "uninstall" in lowered:
            suffix = ".dll" if ("dll" in lowered or "ca" in lowered) else ".exe"
            fixture = base / (name + suffix)
            fixture.write_bytes(PE_FIXTURE)
            kwargs[name] = fixture
        elif parameter.default is inspect.Parameter.empty:
            raise AssertionError("unexpected required build_package parameter: " + name)
    return build_msi.build_package(**kwargs)


def rebuild_package(package, overrides=None, drop_streams=()):
    """Serialize a parsed package again, optionally replacing tables."""
    overrides = overrides or {}
    dropped = set(drop_streams)
    database = msi_format.MsiDatabase()
    for name, rows in package.tables.items():
        if name in ("_Tables", "_Columns"):
            continue
        database.add_table(name, [dict(row) for row in overrides.get(name, rows)])
    for key, data in package.streams.items():
        name, is_table = msi_format.decode_stream_name(key)
        if is_table or name == msi_format.SUMMARY_STREAM_NAME or name in dropped:
            continue
        database.add_stream(name, data)
    return database.build(package.streams[msi_format.SUMMARY_STREAM_NAME])


class PackageChecks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory(prefix="formularly-uninstall-verify-")
        cls.dir = Path(cls._tmp.name)
        cls.source = make_msi_source(cls.dir)
        cls.binary = cls.dir / "formularly.exe"
        cls.desktop = cls.dir / "formularly-desktop.exe"
        cls.binary.write_bytes(pe_executable(marker=b"formularly executable fixture"))
        cls.desktop.write_bytes(pe_executable(marker=b"formularly desktop fixture"))
        cls.version = build_msi.read_version(ROOT)
        cls.msi_bytes, cls.metadata, cls.expected_files = cls._build()
        cls.package = msi_format.read_msi(cls.msi_bytes)
        cls.view = model.package_view(cls.package)

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    @classmethod
    def _build(cls, **extra):
        if extra:
            raise AssertionError("override parameters are not expected here: " + repr(extra))
        return build_fixture_package(cls.dir, cls.source, cls.binary, cls.desktop)

    def test_action_flags_source_sequence_and_data(self):
        report = model.verify_uninstall_data_action(self.view)
        self.assertEqual(error_codes(report), [], model.summarise_report(report))
        info = report["info"]
        self.assertEqual(info.execution, "deferred")
        self.assertTrue(info.impersonates)
        self.assertFalse(info.asynchronous)
        self.assertGreater(report["sequence"], 3500)
        self.assertLess(report["sequence"], 6600)
        self.assertIn("NOT UPGRADINGPRODUCTCODE", report["condition"])
        self.assertIn("REMOVE", report["condition"])
        self.assertIn(report["mechanism"], ("target-command-line", "CustomActionData"))
        self.assertTrue(report["scheduled_data"], report["scheduled_data"])

    def test_legacy_immediate_script_action_is_gone(self):
        actions = {str(row["Action"]): row for row in self.package.tables["CustomAction"]}
        for name, row in actions.items():
            info = model.decode_action_type(int(row["Type"] or 0))
            if name == ACTION:
                self.assertTrue(info.in_script, f"{ACTION} is still immediate (Type {row['Type']})")
                self.assertNotEqual(
                    (info.kind, str(row.get("Source") or "")),
                    ("jscript", "FormularlyUninstall.js"),
                    f"{name} still runs the immediate JScript action",
                )
        binary_names = {str(row["Name"]) for row in self.package.tables.get("Binary", [])}
        self.assertNotIn("FormularlyUninstall.js", binary_names)

    def test_deferred_action_runs_after_removefiles_in_script_order(self):
        properties = {
            "REMOVE": "ALL",
            "UPGRADINGPRODUCTCODE": "",
            "UILevel": "4",
            "LocalAppDataFolder": "C:\\Users\\Example\\AppData\\Local\\",
            "INSTALLDIR": "C:\\Program Files\\Formularly\\",
            "ProductCode": self.metadata["productCode"],
        }
        for row in self.package.tables["Property"]:
            properties.setdefault(str(row["Property"]), str(row.get("Value") or ""))
        result = model.simulate_execute_sequence(
            self.package.tables["InstallExecuteSequence"],
            self.package.tables["CustomAction"],
            properties,
            run_ui_sequence=self.package.tables.get("InstallUISequence"),
        )
        script_actions = result.event_names(phase="script")
        self.assertIn(ACTION, script_actions, "deferred action is not in the execution script")
        self.assertNotIn(ACTION, result.event_names(phase="generation", kind="immediate-ca"))
        self.assertLess(script_actions.index("RemoveFiles"), script_actions.index(ACTION))

    def test_action_is_skipped_on_install_and_upgrade(self):
        properties = dict(self._base_properties())
        actions = self.package.tables["CustomAction"]
        rows = self.package.tables["InstallExecuteSequence"]
        install = model.simulate_execute_sequence(rows, actions, dict(properties, REMOVE="", UPGRADINGPRODUCTCODE=""))
        self.assertNotIn(ACTION, install.event_names())
        upgrade = model.simulate_execute_sequence(
            rows, actions, dict(properties, REMOVE="ALL", UPGRADINGPRODUCTCODE="{11111111-2222-3333-4444-555555555555}")
        )
        self.assertNotIn(ACTION, upgrade.event_names())
        uninstall = model.simulate_execute_sequence(rows, actions, dict(properties))
        self.assertIn(ACTION, uninstall.event_names())

    def _base_properties(self):
        properties = {
            "REMOVE": "ALL",
            "UPGRADINGPRODUCTCODE": "",
            "UILevel": "4",
            "LocalAppDataFolder": "C:\\Users\\Example\\AppData\\Local\\",
            "INSTALLDIR": "C:\\Program Files\\Formularly\\",
            "ProductCode": self.metadata["productCode"],
        }
        for row in self.package.tables["Property"]:
            properties.setdefault(str(row["Property"]), str(row.get("Value") or ""))
        return properties

    def test_keep_choice_reaches_the_deferred_action_or_condition(self):
        report = model.verify_uninstall_data_action(self.view)
        scheduled = " ".join(str(value) for value in report["scheduled_data"].values())
        setter_text = " ".join(str(row.get("Target") or "") for row in report["setter_rows"])
        combined = (scheduled + " " + setter_text).lower()
        has_mode_word = any(word in combined for word in ("keep", "remove", "delete", "purge"))
        has_choice_property = bool(report["choice_properties"])
        # The choice may instead be made inside the deferred helper, which
        # then needs the installer's UI level to know whether to ask.
        has_ui_level = "ui=" in combined or "[uilevel]" in combined
        self.assertTrue(
            has_mode_word or has_choice_property or has_ui_level,
            f"no keep/remove switch or UI level reaches {ACTION}: scheduled={scheduled!r} "
            f"condition={report['condition']!r}",
        )
        # A choice property that changes the condition must switch the action
        # off for keep (if the decision is taken in the condition).
        for prop, values in report["choice_effect"].items():
            if values.get("1") != values.get("0") or values.get("1") != values.get("empty"):
                self.assertTrue(
                    (values["1"] and not values["0"]) or (not values["1"] and values["0"]),
                    f"choice property {prop} does not change the action condition: {values}",
                )

    def test_ui_level_reaches_the_deferred_action(self):
        actions = self.package.tables["CustomAction"]
        rows = self.package.tables["InstallExecuteSequence"]
        resolved = {}
        for level in ("2", "5"):
            props = dict(self._base_properties(), UILevel=level)
            result = model.simulate_execute_sequence(rows, actions, props)
            scheduled = result.scheduled_data.get(ACTION, {})
            resolved[level] = " ".join(str(value) for value in scheduled.values())
        self.assertIn("2", resolved["2"])
        self.assertIn("5", resolved["5"])
        self.assertNotEqual(resolved["2"], resolved["5"])
        self.assertIn("Formularly", resolved["2"])

    def test_payload_scripts_match_repository_sources(self):
        file_rows = {str(row["File"]): row for row in self.package.tables["File"]}
        found = 0
        for key, row in file_rows.items():
            name = str(row.get("FileName") or "").split("|")[-1]
            if name in ("common.ps1", "uninstall.ps1"):
                source = WIN / name
                self.assertIn(key, self.package.cab)
                self.assertEqual(self.package.cab[key], source.read_bytes(), f"packaged {name} differs from source")
                found += 1
        self.assertEqual(found, 2)

    def test_build_is_deterministic(self):
        second, second_meta, _ = self._build()
        self.assertEqual(self.msi_bytes, second)
        self.assertEqual(self.metadata["packageCode"], second_meta["packageCode"])
        self.assertEqual(hashlib.sha256(self.msi_bytes).hexdigest(), hashlib.sha256(second).hexdigest())

    def test_package_validator_accepts_the_generated_package(self):
        report = msi_format.validate_msi(self.msi_bytes, expected_files=self.expected_files)
        self.assertTrue(report["ok"], report["problems"])

    def test_helper_artifact_is_present_and_executable(self):
        row = next(row for row in self.package.tables["CustomAction"] if str(row["Action"]) == ACTION)
        info = model.decode_action_type(int(row["Type"] or 0))
        source = str(row.get("Source") or "")
        if info.source_kind == "binary":
            data = self.view.streams.get("Binary." + source)
            self.assertIsNotNone(data)
            self.assertEqual(data[:2], b"MZ")
        elif info.source_kind == "file":
            file_row = next((r for r in self.package.tables["File"] if str(r["File"]) == source), None)
            self.assertIsNotNone(file_row)
            self.assertEqual(self.package.cab[source][:2], b"MZ")


class PackageValidatorMutationTests(unittest.TestCase):
    """The generator's own validator must reject broken variants of the action.

    A valid package is serialized again with one row changed, then read and
    validated by the package's validator.  A validator that accepts any of
    these variants would let an immediate, system-context, mis-sequenced or
    unconditioned removal action reach a Windows installation.
    """

    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory(prefix="formularly-validator-verify-")
        cls.dir = Path(cls._tmp.name)
        cls.source = make_msi_source(cls.dir)
        cls.binary = cls.dir / "formularly.exe"
        cls.desktop = cls.dir / "formularly-desktop.exe"
        cls.binary.write_bytes(pe_executable(marker=b"formularly executable fixture"))
        cls.desktop.write_bytes(pe_executable(marker=b"formularly desktop fixture"))
        cls.msi_bytes, cls.metadata, cls.expected_files = build_fixture_package(
            cls.dir, cls.source, cls.binary, cls.desktop
        )
        cls.package = msi_format.read_msi(cls.msi_bytes)

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def mutate_actions(self, **changes):
        rows = [dict(row) for row in self.package.tables["CustomAction"]]
        for row in rows:
            if str(row["Action"]) == ACTION:
                for key, value in changes.items():
                    row[key] = value
        return rows

    def mutate_sequence(self, **changes):
        rows = [dict(row) for row in self.package.tables["InstallExecuteSequence"]]
        for row in rows:
            if str(row["Action"]) == ACTION:
                for key, value in changes.items():
                    row[key] = value
        return rows

    def assert_rejected(self, msi_bytes):
        try:
            report = msi_format.validate_msi(msi_bytes)
        except ValueError:
            return
        self.assertFalse(report["ok"], "validator accepted a broken variant")

    def test_unmodified_rebuild_validates(self):
        data = rebuild_package(self.package)
        report = msi_format.validate_msi(data)
        self.assertTrue(report["ok"], report["problems"])

    def test_validator_rejects_immediate_action_type(self):
        rows = self.mutate_actions(Type=int(next(
            row["Type"] for row in self.package.tables["CustomAction"] if str(row["Action"]) == ACTION
        )) & ~0x400)
        self.assert_rejected(rebuild_package(self.package, {"CustomAction": rows}))

    def test_validator_rejects_noimpersonate_flag(self):
        row = next(row for row in self.package.tables["CustomAction"] if str(row["Action"]) == ACTION)
        rows = self.mutate_actions(Type=int(row["Type"]) | 0x800)
        self.assert_rejected(rebuild_package(self.package, {"CustomAction": rows}))

    def test_validator_rejects_rollback_or_commit_only_type(self):
        row = next(row for row in self.package.tables["CustomAction"] if str(row["Action"]) == ACTION)
        rows = self.mutate_actions(Type=int(row["Type"]) | 0x100)
        self.assert_rejected(rebuild_package(self.package, {"CustomAction": rows}))

    def test_validator_rejects_sequence_before_removefiles(self):
        rows = self.mutate_sequence(Sequence=3400)
        self.assert_rejected(rebuild_package(self.package, {"InstallExecuteSequence": rows}))

    def test_validator_rejects_sequence_outside_script(self):
        rows = self.mutate_sequence(Sequence=6700)
        self.assert_rejected(rebuild_package(self.package, {"InstallExecuteSequence": rows}))

    def test_validator_rejects_unconditioned_action(self):
        rows = self.mutate_sequence(Condition=None)
        self.assert_rejected(rebuild_package(self.package, {"InstallExecuteSequence": rows}))

    def test_validator_rejects_action_without_upgrade_exclusion(self):
        rows = self.mutate_sequence(Condition='REMOVE="ALL"')
        self.assert_rejected(rebuild_package(self.package, {"InstallExecuteSequence": rows}))

    def test_validator_rejects_inverted_condition(self):
        rows = self.mutate_sequence(Condition="NOT REMOVE AND UPGRADINGPRODUCTCODE")
        self.assert_rejected(rebuild_package(self.package, {"InstallExecuteSequence": rows}))

    def _setter_rows(self, **changes):
        rows = [dict(row) for row in self.package.tables["CustomAction"]]
        found = False
        for row in rows:
            info = model.decode_action_type(int(row["Type"] or 0))
            if info.basic == 51 and str(row.get("Source") or "") == ACTION:
                found = True
                for key, value in changes.items():
                    row[key] = value
        return rows if found else None

    def test_validator_rejects_customactiondata_without_formularly_segment(self):
        rows = self._setter_rows(Target="base=[LocalAppDataFolder];ui=[UILevel]")
        if rows is None:
            self.skipTest("no type 51 CustomActionData setter found")
        self.assert_rejected(rebuild_package(self.package, {"CustomAction": rows}))

    def test_validator_rejects_wrong_setter_property_name(self):
        rows = self._setter_rows(Source="SomeOtherProperty")
        if rows is None:
            self.skipTest("no type 51 CustomActionData setter found")
        self.assert_rejected(rebuild_package(self.package, {"CustomAction": rows}))

    def test_validator_rejects_deferred_setter(self):
        row = next(
            (row for row in self.package.tables["CustomAction"]
             if model.decode_action_type(int(row["Type"] or 0)).basic == 51
             and str(row.get("Source") or "") == ACTION),
            None,
        )
        if row is None:
            self.skipTest("no type 51 CustomActionData setter found")
        rows = self._setter_rows(Type=int(row["Type"]) | 0x400)
        self.assert_rejected(rebuild_package(self.package, {"CustomAction": rows}))

    def test_validator_rejects_setter_after_the_action(self):
        rows = [dict(row) for row in self.package.tables["InstallExecuteSequence"]]
        found = False
        action_seq = next(int(r["Sequence"]) for r in rows if str(r["Action"]) == ACTION)
        for row in rows:
            if str(row["Action"]) not in (ACTION, "FormularlySetRemoveData"):
                info = next(
                    (model.decode_action_type(int(a["Type"] or 0)) for a in self.package.tables["CustomAction"]
                     if str(a["Action"]) == str(row["Action"])),
                    None,
                )
                if info is not None and info.basic == 51 and str(
                    next(a.get("Source") or "" for a in self.package.tables["CustomAction"]
                         if str(a["Action"]) == str(row["Action"]))
                ) == ACTION:
                    row["Sequence"] = action_seq + 20
                    found = True
        if not found:
            self.skipTest("no type 51 CustomActionData setter in the execute sequence")
        self.assert_rejected(rebuild_package(self.package, {"InstallExecuteSequence": rows}))

    def test_validator_rejects_deferred_action_in_ui_sequence(self):
        rows = [dict(row) for row in self.package.tables["InstallUISequence"]]
        rows.append({"Action": ACTION, "Condition": None, "Sequence": 1290})
        self.assert_rejected(rebuild_package(self.package, {"InstallUISequence": rows}))

    def test_build_requires_the_helper_binary(self):
        signature = inspect.signature(build_msi.build_package)
        if "remove_data_binary" not in signature.parameters:
            self.skipTest("build_package has no remove_data_binary parameter")
        with self.assertRaises(FileNotFoundError):
            build_msi.build_package(
                source_root=self.source,
                binary=self.binary,
                desktop_binary=self.desktop,
                version=build_msi.read_version(ROOT),
            )

    def test_package_code_tracks_the_helper_binary(self):
        signature = inspect.signature(build_msi.build_package)
        if "remove_data_binary" not in signature.parameters:
            self.skipTest("build_package has no remove_data_binary parameter")
        helper = self.dir / "helper-one.dll"
        helper.write_bytes(PE_FIXTURE)
        first, first_meta, _ = build_msi.build_package(
            source_root=self.source, binary=self.binary, desktop_binary=self.desktop,
            version=build_msi.read_version(ROOT), remove_data_binary=helper,
        )
        helper.write_bytes(PE_FIXTURE + b"changed")
        second, second_meta, _ = build_msi.build_package(
            source_root=self.source, binary=self.binary, desktop_binary=self.desktop,
            version=build_msi.read_version(ROOT), remove_data_binary=helper,
        )
        self.assertNotEqual(first, second)
        self.assertNotEqual(first_meta["packageCode"], second_meta["packageCode"])
        self.assertEqual(first_meta["productCode"], second_meta["productCode"])
        row = next(row for row in self.package.tables["CustomAction"] if str(row["Action"]) == ACTION)
        info = model.decode_action_type(int(row["Type"] or 0))
        if info.source_kind == "binary":
            stream_name = msi_format.encode_stream_name("Binary." + str(row["Source"]), False)
            stream = msi_format.read_msi(first).streams.get(stream_name)
            self.assertEqual(stream, PE_FIXTURE)

    def test_validator_rejects_missing_source_stream(self):
        row = next(row for row in self.package.tables["CustomAction"] if str(row["Action"]) == ACTION)
        info = model.decode_action_type(int(row["Type"] or 0))
        if info.source_kind != "binary":
            self.skipTest("action uses a File table source")
        data = rebuild_package(self.package, drop_streams={"Binary." + str(row["Source"])})
        with self.assertRaises(ValueError):
            msi_format.read_msi(data)

    def test_validator_rejects_cleared_stream_cell(self):
        rows = [dict(row) for row in self.package.tables["Binary"]]
        row = next(row for row in self.package.tables["CustomAction"] if str(row["Action"]) == ACTION)
        info = model.decode_action_type(int(row["Type"] or 0))
        if info.source_kind != "binary":
            self.skipTest("action uses a File table source")
        for binary_row in rows:
            if str(binary_row["Name"]) == str(row["Source"]):
                binary_row["Data"] = 0
        data = rebuild_package(self.package, {"Binary": rows})
        with self.assertRaises(ValueError):
            msi_format.read_msi(data)


class ScriptUninstallerParityTests(unittest.TestCase):
    def setUp(self):
        if not PWSH:
            self.skipTest("PowerShell is not installed")
        self.tmp = tempfile.TemporaryDirectory(prefix="formularly-script-data-")
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def run_common(self, script):
        env = os.environ.copy()
        env["FORMULARLY_SOURCE"] = str(ROOT)
        command = ". " + ps_quote(COMMON) + "\n" + script
        return subprocess.run(
            [PWSH, "-NoProfile", "-NonInteractive", "-Command", command],
            cwd=str(ROOT), env=env, capture_output=True, text=True, encoding="utf-8", errors="replace",
        )

    def test_folder_list_matches_the_helper_contract(self):
        result = self.run_common("(Get-FormularlyUserDataFolders) -join ','")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(result.stdout.strip(), ",".join(FOLDERS))

    def test_script_removes_the_three_folders_and_keeps_other_files(self):
        data_dir = self.dir / "Formularly"
        for name in FOLDERS:
            (data_dir / name).mkdir(parents=True)
            (data_dir / name / "item.txt").write_text(name, encoding="utf-8")
        (data_dir / "keep.txt").write_text("keep", encoding="utf-8")
        script = "\n".join([
            "$removed = @(Remove-FormularlyUserData -DataDir " + ps_quote(str(data_dir)) + ")",
            "Write-Output ('removed:' + $removed.Count)",
        ])
        result = self.run_common(script)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("removed:3", result.stdout)
        for name in FOLDERS:
            self.assertFalse((data_dir / name).exists())
        self.assertTrue((data_dir / "keep.txt").is_file())
        self.assertTrue(data_dir.is_dir())

    def test_script_removes_empty_parent_folder(self):
        data_dir = self.dir / "Formularly"
        for name in FOLDERS:
            (data_dir / name).mkdir(parents=True)
        script = "Remove-FormularlyUserData -DataDir " + ps_quote(str(data_dir)) + " | Out-Null"
        result = self.run_common(script)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertFalse(data_dir.exists())

    def test_script_failure_message_is_plain(self):
        if os.name != "nt" and hasattr(os, "geteuid") and os.geteuid() == 0:
            self.skipTest("root can delete through read-only folder permissions")
        data_dir = self.dir / "Formularly"
        runtime = data_dir / "runtime"
        runtime.mkdir(parents=True)
        (runtime / "locked.txt").write_text("locked", encoding="utf-8")
        restore = None
        if os.name == "nt":
            handle = open(runtime / "locked.txt", "rb")
            restore = handle.close
        else:
            data_dir.chmod(0o555)
            restore = lambda: data_dir.chmod(0o755)
        try:
            script = "\n".join([
                "try {",
                "  [void](Remove-FormularlyUserData -DataDir " + ps_quote(str(data_dir))
                + " -Attempts 2 -RetryDelayMilliseconds 0)",
                "  Write-Output 'REMOVED'",
                "} catch { Write-Output ('ERROR:' + $_.Exception.Message) }",
            ])
            result = self.run_common(script)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            if "REMOVED" in result.stdout:
                self.skipTest("this filesystem did not enforce the read-only condition")
            self.assertIn("Could not remove Formularly data folder", result.stdout)
            self.assertIn("runtime", result.stdout)
            self.assertIn("delete the folder yourself", result.stdout)
        finally:
            if restore is not None:
                restore()

    def test_dry_run_keeps_and_removes_flags_are_consistent(self):
        data_dir = self.dir / "Formularly"
        for name in FOLDERS:
            (data_dir / name).mkdir(parents=True)
        env = os.environ.copy()
        env["FORMULARLY_SOURCE"] = str(ROOT)
        base = [PWSH, "-NoProfile", "-NonInteractive", "-File", str(UNINSTALL),
                "-InstallDir", str(self.dir / "install"), "-DryRun", "-DataDir", str(data_dir)]
        kept = subprocess.run(base + ["-KeepData"], env=env, capture_output=True, text=True, encoding="utf-8")
        removed = subprocess.run(base + ["-RemoveData"], env=env, capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(kept.returncode, 0, kept.stdout + kept.stderr)
        self.assertEqual(removed.returncode, 0, removed.stdout + removed.stderr)
        kept_plan = json.loads(kept.stdout)
        removed_plan = json.loads(removed.stdout)
        self.assertFalse(kept_plan["removeData"])
        self.assertTrue(removed_plan["removeData"])
        for name in FOLDERS:
            self.assertTrue((data_dir / name).is_dir())


if __name__ == "__main__":
    unittest.main()
