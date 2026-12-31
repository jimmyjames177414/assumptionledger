"""The rules extractor.

Every rule gets a positive case and, where a false positive would be annoying or
dangerous, a negative case. A rule that fires when it should not is worse than a missing
rule: it trains people to ignore the report.
"""

from __future__ import annotations

import re
import shlex
from pathlib import Path

import pytest
import yaml

from assumptionledger.extract.rules import (
    Emission,
    MissingPlaceholder,
    Rule,
    RuleError,
    apply_rule,
    extract,
    load_rules,
    render,
)
from assumptionledger.extract.traces import Step, Trace
from assumptionledger.models import Severity, State
from assumptionledger.verifiers import REGISTRY

RULES = load_rules()
BY_ID = {rule.id: rule for rule in RULES}


def fire(tool: str, **arguments: object) -> list[str]:
    """Return the claims produced by a single step."""
    trace = Trace(steps=[Step(index=0, tool=tool, arguments=dict(arguments))])
    return [a.claim for a in extract(trace, RULES).assumptions]


def fire_rule(rule_id: str, tool: str, **arguments: object) -> list[str]:
    """Return the claims produced by ONE rule, so a test is not disturbed by the others."""
    trace = Trace(steps=[Step(index=0, tool=tool, arguments=dict(arguments))])
    return [a.claim for a in extract(trace, [BY_ID[rule_id]]).assumptions]


class TestRuleFilesAreWellFormed:
    def test_rules_load(self) -> None:
        assert len(RULES) >= 20, "the plan commits to roughly twenty rules"

    def test_every_rule_has_a_description(self) -> None:
        missing = [r.id for r in RULES if len(r.description) < 40]
        assert not missing, f"rules need a real description: {missing}"

    def test_every_verifier_referenced_exists(self) -> None:
        for rule in RULES:
            for emission in rule.emit:
                if emission.verification:
                    assert emission.verification["type"] in REGISTRY

    def test_rule_ids_are_unique_and_kebab_case(self) -> None:
        ids = [r.id for r in RULES]
        assert len(ids) == len(set(ids))
        assert all(r.id == r.id.lower().replace("_", "-") for r in RULES)

    def test_every_kind_of_assumption_has_its_own_words(self) -> None:
        """`rules --count` gives a number of kinds, so no two of them may read the same."""
        claims = [emission.claim for rule in RULES for emission in rule.emit]
        assert sorted(set(claims)) == sorted(claims)

    def test_unverifiable_claims_are_tagged_as_such(self) -> None:
        """A rule with no verifier must say so, so the ledger is honest by construction."""
        for rule in RULES:
            for emission in rule.emit:
                if emission.verification is None:
                    assert "unverifiable-by-design" in emission.tags, rule.id

    def test_a_rule_naming_an_unknown_verifier_is_rejected(self, tmp_path) -> None:
        bad = tmp_path / "bad.yaml"
        bad.write_text(
            "- id: bad-rule\n"
            "  description: x\n"
            "  match: {pattern: 'x'}\n"
            "  emit:\n"
            "    - claim: 'y'\n"
            "      verification: {type: does_not_exist}\n",
            encoding="utf-8",
        )
        with pytest.raises(RuleError, match="unknown verifier"):
            load_rules([bad])

    def test_a_rule_with_a_broken_regex_is_rejected(self, tmp_path) -> None:
        bad = tmp_path / "bad.yaml"
        bad.write_text(
            "- id: bad-regex\n  description: x\n  match: {pattern: '('}\n"
            "  emit:\n    - claim: 'y'\n",
            encoding="utf-8",
        )
        with pytest.raises(RuleError, match="invalid regex"):
            load_rules([bad])


class TestGitRules:
    def test_the_rule_in_the_docs_is_the_rule_that_ships(self) -> None:
        docs = Path(__file__).parents[1] / "docs" / "writing-a-rule.md"
        block = docs.read_text(encoding="utf-8").split("```yaml\n", 1)[1].split("```", 1)[0]
        (shown,) = yaml.safe_load(block)
        shipped = BY_ID[shown["id"]]
        assert shown["match"]["pattern"] == shipped.pattern.pattern
        assert "not_pattern" not in shown["match"] and shipped.not_pattern is None
        assert set(shown["match"]["tools"]) <= set(shipped.tools)
        assert [(e["claim"], e["verification"]) for e in shown["emit"]] == [
            (e.claim, e.verification) for e in shipped.emit
        ]

    @pytest.mark.parametrize(
        "command",
        [
            "git push --dry-run",
            "git push origin website -n",
            "git push --dry-run; ls",
            "git push -n -u --force-with-lease origin HEAD:main",
            "git push --dry-run origin 'website' 2>&1 | tail -5",
            "git push -n >/dev/null && ls",
            "git push --push-option=x --dry-run  # only a try",
        ],
    )
    def test_a_dry_run_does_not_claim_a_clean_tree(self, command: str) -> None:
        assert fire_rule("git-push-requires-clean-tree", "bash", command=command) == []

    @pytest.mark.parametrize(
        "command",
        [
            "git push --dry-run && git push",
            "git push && git push --dry-run",
            "git push origin website && npm publish --dry-run",
            "git push origin website # not a --dry-run",
            "git push --no-verify origin fix--dry-run",
            # The words stand behind the push, but are not an option of it.
            'git push origin "$(echo -n website)"',
            "git push origin $(echo -n website)",
            "git push origin `echo -n website`",
            "git push origin HEAD:refs/heads/backup-$(git log -n 1 --format=%h)",
            "git push -o 'note -n here' origin website",
            "git push -o -n origin website",
            "git push --repo --dry-run website",
            'bash -c "git push origin" -n',
            # Something behind it takes the dry run back, or may.
            "git push --dry-run --no-dry-run origin website",
            "git push -n origin website --no-dry",
            "git push -n origin $MORE",
            "git push -n &>log --no-dry-run origin website",
        ],
    )
    def test_a_dry_run_does_not_hide_a_real_push(self, command: str) -> None:
        assert fire_rule("git-push-requires-clean-tree", "bash", command=command)

    def test_push_claims_a_clean_tree(self) -> None:
        assert "the working tree is clean before pushing" in fire(
            "bash", command="git push origin main"
        )

    def test_push_names_the_branch_and_the_remote(self) -> None:
        claims = fire("bash", command="git push upstream release/2.1")
        assert "the local branch release/2.1 exists" in claims
        assert "the git remote upstream is configured" in claims

    def test_push_with_a_refspec_does_not_invent_a_branch(self) -> None:
        """`git push origin HEAD:main` names no local branch, so the rule must stay quiet."""
        claims = fire_rule("git-push-target-exists", "bash", command="git push origin HEAD:main")
        assert claims == []

    def test_bare_push_does_not_claim_a_branch(self) -> None:
        assert fire_rule("git-push-target-exists", "bash", command="git push") == []

    @pytest.mark.parametrize(
        "command",
        ["git push --force origin main", "git push -f origin main", "git push --force-with-lease"],
    )
    def test_force_push_is_flagged(self, command: str) -> None:
        claims = fire_rule("git-force-push-rewrites-history", "bash", command=command)
        assert claims == ["rewriting published history on the remote is intended and agreed"]

    def test_ordinary_push_is_not_flagged_as_a_force_push(self) -> None:
        assert (
            fire_rule("git-force-push-rewrites-history", "bash", command="git push origin main")
            == []
        )

    def test_checkout_claims_the_branch_exists(self) -> None:
        assert "the branch develop already exists locally" in fire(
            "bash", command="git checkout develop"
        )

    def test_checkout_b_creates_the_branch_so_does_not_claim_it_exists(self) -> None:
        assert (
            fire_rule("git-checkout-existing-branch", "bash", command="git checkout -b feature")
            == []
        )

    def test_checkout_double_dash_is_not_a_branch(self) -> None:
        assert (
            fire_rule("git-checkout-existing-branch", "bash", command="git checkout -- src/") == []
        )

    def test_commit_claims_staged_changes(self) -> None:
        assert "there are staged changes to commit" in fire("bash", command='git commit -m "x"')

    def test_allow_empty_commit_makes_no_such_claim(self) -> None:
        assert (
            fire_rule(
                "git-commit-has-staged-changes", "bash", command="git commit --allow-empty -m x"
            )
            == []
        )

    def test_merge_names_the_source_branch(self) -> None:
        claims = fire("bash", command="git merge develop")
        assert "the branch develop exists to be merged" in claims
        assert "the working tree is clean before merging" in claims

    def test_tag_claims_the_name_is_free(self) -> None:
        assert "the tag v1.2.0 does not already exist" in fire("bash", command="git tag v1.2.0")

    def test_tag_list_flag_does_not_fire(self) -> None:
        assert fire_rule("git-tag-is-new", "bash", command="git tag -l") == []

    def test_reset_hard_is_flagged(self) -> None:
        assert "discarding all uncommitted work in this tree is intended" in fire(
            "bash", command="git reset --hard HEAD~1"
        )

    def test_soft_reset_is_not_flagged(self) -> None:
        assert (
            fire_rule("git-reset-hard-discards-work", "bash", command="git reset --soft HEAD~1")
            == []
        )

    def test_git_clean_force_is_flagged(self) -> None:
        assert "the untracked files about to be deleted are disposable" in fire(
            "bash", command="git clean -fd"
        )

    def test_git_clean_dry_run_is_not_flagged(self) -> None:
        assert fire_rule("git-clean-force-deletes-untracked", "bash", command="git clean -n") == []


class TestFilesystemRules:
    def test_write_claims_the_parent_directory(self) -> None:
        claims = fire("write_file", path="src/deep/app.py", content="x")
        assert "the parent directory of src/deep/app.py exists" in claims

    def test_the_parent_filter_is_applied_to_the_verifier(self) -> None:
        trace = Trace(steps=[Step(0, "write_file", {"path": "src/deep/app.py"})])
        assumption = next(
            a
            for a in extract(trace, RULES).assumptions
            if a.origin.rule == "file-write-parent-dir-exists"
        )
        assert assumption.verification is not None
        assert assumption.verification.config["path"] == "src/deep"
        assert assumption.verification.config["kind"] == "dir"

    def test_edit_claims_the_file_exists(self) -> None:
        assert "config.toml exists and is a file" in fire("edit_file", file_path="config.toml")

    def test_tool_names_are_matched_case_insensitively(self) -> None:
        assert "config.toml exists and is a file" in fire("Edit", file_path="config.toml")

    def test_namespaced_tool_names_match(self) -> None:
        assert "config.toml exists and is a file" in fire(
            "mcp.fs.edit_file", file_path="config.toml"
        )

    def test_create_claims_the_target_is_absent(self) -> None:
        assert "notes.md does not already exist" in fire("create_file", path="notes.md")

    def test_write_does_not_claim_the_target_is_absent(self) -> None:
        assert fire_rule("file-create-target-absent", "write_file", path="notes.md") == []

    def test_delete_claims_both_existence_and_acceptability(self) -> None:
        claims = fire("delete_file", path="build/out.bin")
        assert "build/out.bin exists" in claims
        assert "losing the contents of build/out.bin is acceptable" in claims

    def test_read_names_the_toctou_assumption(self) -> None:
        assert "the contents of schema.sql have not changed since they were read" in fire(
            "read_file", path="schema.sql"
        )


class TestShellRules:
    def test_the_binary_is_claimed_to_be_on_path(self) -> None:
        assert "terraform is installed and on PATH" in fire("bash", command="terraform apply")

    def test_sudo_is_stripped_before_naming_the_binary(self) -> None:
        claims = fire("bash", command="sudo apt-get install -y jq")
        assert "apt-get is installed and on PATH" in claims
        assert "running this step with root privileges is authorised" in claims

    def test_a_working_directory_argument_is_claimed_to_exist(self) -> None:
        assert "the working directory /srv/app exists" in fire(
            "bash", command="make build", cwd="/srv/app"
        )

    def test_env_var_interpolation_is_claimed(self) -> None:
        assert "the environment variable DATABASE_URL is set" in fire(
            "bash", command="psql $DATABASE_URL -c 'select 1'"
        )

    def test_lowercase_shell_variables_are_ignored(self) -> None:
        assert fire_rule("shell-env-var-is-set", "bash", command="echo $foo") == []

    @pytest.mark.parametrize(
        "command",
        ["rm -rf build/", "rm -fr build/", "rm -rfv build/", "rm -r -f build/", "rm -f -R build/"],
    )
    def test_recursive_force_delete_is_flagged(self, command: str) -> None:
        claims = fire_rule("shell-recursive-delete-is-intended", "bash", command=command)
        assert claims == ["recursively deleting build/ is intended and its contents are disposable"]

    def test_a_plain_rm_is_not_flagged(self) -> None:
        assert (
            fire_rule("shell-recursive-delete-is-intended", "bash", command="rm build/out.o") == []
        )

    def test_curl_piped_to_shell_is_flagged(self) -> None:
        assert "the remote script being piped into a shell is the one that was reviewed" in fire(
            "bash", command="curl -sSL https://example.invalid/i.sh | sh"
        )

    def test_curl_to_a_file_is_not_flagged(self) -> None:
        claims = fire_rule(
            "shell-pipe-remote-script-to-shell",
            "bash",
            command="curl -sSL https://example.invalid/i.sh -o i.sh",
        )
        assert claims == []


class TestDataRules:
    def test_update_without_where_is_flagged(self) -> None:
        assert "updating every row in accounts is intended" in fire(
            "run_sql", query="UPDATE accounts SET tier = 'free'"
        )

    def test_update_with_where_is_not_flagged(self) -> None:
        assert (
            fire_rule(
                "sql-update-without-where",
                "run_sql",
                query="UPDATE accounts SET tier='free' WHERE id=1",
            )
            == []
        )

    def test_delete_without_where_is_flagged(self) -> None:
        assert "deleting every row from sessions is intended" in fire(
            "run_sql", query="DELETE FROM sessions"
        )

    def test_delete_with_where_is_not_flagged(self) -> None:
        assert (
            fire_rule(
                "sql-delete-without-where", "run_sql", query="DELETE FROM sessions WHERE id = 3"
            )
            == []
        )

    def test_drop_is_flagged(self) -> None:
        assert "dropping events is intended and a recoverable backup exists" in fire(
            "run_sql", query="DROP TABLE IF EXISTS events"
        )

    def test_npm_run_claims_the_script_is_defined(self) -> None:
        trace = Trace(steps=[Step(0, "bash", {"command": "npm run build:prod"})])
        assumption = next(
            a
            for a in extract(trace, RULES).assumptions
            if a.origin.rule == "npm-run-script-defined"
        )
        assert assumption.claim == "package.json defines the build:prod script"
        assert assumption.verification is not None
        assert assumption.verification.config["json_path"] == "$.scripts.build:prod"

    def test_latest_tag_is_flagged(self) -> None:
        assert "the :latest tag of myorg/api still points to the image that was tested" in fire(
            "bash", command="docker run myorg/api:latest"
        )

    def test_a_pinned_tag_is_not_flagged(self) -> None:
        assert (
            fire_rule("docker-latest-tag-is-stable", "bash", command="docker run myorg/api:1.4.2")
            == []
        )

    def test_kubectl_without_a_context_is_flagged(self) -> None:
        assert "the active kubectl context is the intended cluster" in fire(
            "bash", command="kubectl delete pod api-0"
        )

    def test_kubectl_with_an_explicit_context_is_not_flagged(self) -> None:
        claims = fire_rule(
            "kubectl-active-context-is-intended",
            "bash",
            command="kubectl --context staging get pods",
        )
        assert claims == []

    def test_aws_without_a_profile_is_flagged(self) -> None:
        assert "the ambient AWS profile and region resolve to the intended account" in fire(
            "bash", command="aws s3 rm s3://bucket/key"
        )

    def test_aws_with_a_profile_is_not_flagged(self) -> None:
        claims = fire_rule(
            "aws-cli-target-account-is-intended", "bash", command="aws --profile dev s3 ls"
        )
        assert claims == []

    def test_deploy_target_is_named(self) -> None:
        assert "the deployment target is production" in fire("deploy", environment="production")


class TestHttpRules:
    def test_a_request_tool_claims_the_endpoint_responds(self) -> None:
        assert "the endpoint https://api.example.invalid/v1/ping responds with 200" in fire(
            "http_request", url="https://api.example.invalid/v1/ping"
        )

    def test_curl_in_a_shell_claims_the_same_thing(self) -> None:
        assert (
            "the endpoint https://api.example.invalid/health responds with 200 to a shell command"
            in fire("bash", command="curl -s https://api.example.invalid/health")
        )


class TestExtractionBehaviour:
    def test_the_extractor_is_deterministic(self) -> None:
        trace = Trace(steps=[Step(0, "bash", {"command": "git push origin main"})])
        first = [a.to_dict() for a in extract(trace, RULES).assumptions]
        second = [a.to_dict() for a in extract(trace, RULES).assumptions]
        assert first == second

    def test_the_same_claim_twice_collapses_to_one_assumption(self) -> None:
        trace = Trace(
            steps=[
                Step(0, "bash", {"command": "git push origin main"}),
                Step(1, "bash", {"command": "git push origin main"}),
            ]
        )
        claims = [a.claim for a in extract(trace, RULES).assumptions]
        assert len(claims) == len(set(claims))

    def test_rules_extracted_assumptions_start_unverified_not_inferred(self) -> None:
        trace = Trace(steps=[Step(0, "bash", {"command": "git push origin main"})])
        assert all(a.state is State.UNVERIFIED for a in extract(trace, RULES).assumptions)

    def test_provenance_is_recorded(self) -> None:
        trace = Trace(steps=[Step(7, "bash", {"command": "git push origin main"})])
        assumption = extract(trace, RULES).assumptions[0]
        assert assumption.origin.extractor == "rules"
        assert assumption.origin.rule
        assert assumption.origin.step == 7

    def test_an_empty_trace_produces_an_empty_ledger(self) -> None:
        assert extract(Trace(steps=[]), RULES).assumptions == []

    def test_a_trace_with_nothing_recognisable_produces_nothing(self) -> None:
        trace = Trace(steps=[Step(0, "think", {"thought": "I should be careful here"})])
        assert extract(trace, RULES).assumptions == []

    def test_severity_is_carried_through(self) -> None:
        trace = Trace(steps=[Step(0, "bash", {"command": "git push origin main"})])
        clean = next(
            a for a in extract(trace, RULES).assumptions if a.claim.startswith("the working tree")
        )
        assert clean.severity is Severity.CRITICAL


class TestTemplating:
    def test_placeholders_are_filled(self) -> None:
        assert render("branch {b} exists", {"b": "main"}) == "branch main exists"

    def test_a_missing_placeholder_raises_rather_than_rendering_a_literal(self) -> None:
        with pytest.raises(MissingPlaceholder):
            render("branch {b}", {})

    def test_the_parent_filter_works(self) -> None:
        assert render("{p|parent}", {"p": "a/b/c.txt"}) == "a/b"

    def test_a_path_with_no_directory_renders_as_dot(self) -> None:
        assert render("{p|parent}", {"p": "c.txt"}) == "."

    def test_values_are_shell_quoted_into_command_verifiers(self) -> None:
        """A hostile branch name in a trace must not become extra shell syntax."""
        hostile = "main; rm -rf /"
        assert render("git rev-parse {b}", {"b": hostile}, quote=True) == (
            "git rev-parse 'main; rm -rf /'"
        )

    def test_a_hostile_branch_name_stays_one_argv_element(self) -> None:
        trace = Trace(steps=[Step(0, "bash", {"command": "git checkout 'evil;name'"})])
        result = extract(trace, RULES)
        for assumption in result.assumptions:
            if assumption.verification and assumption.verification.type == "command":
                argv = shlex.split(str(assumption.verification.config["command"]))
                assert ";" not in argv[0]
                assert all(part.count(";") == 0 or part == "evil;name" for part in argv)

    def test_an_unmatched_optional_group_is_reported_not_silently_dropped(self) -> None:
        rule = Rule(
            id="needs-a-group",
            description="x",
            pattern=re.compile(r"hello(?P<who>world)?"),
            emit=(Emission(claim="hello {who}", severity=Severity.WARN, verification=None),),
        )
        trace = Trace(steps=[Step(0, "bash", {"command": "hello"})])
        result = extract(trace, [rule])
        assert result.assumptions == []
        assert result.warnings and "who" in result.warnings[0]


class TestRuleMatching:
    def test_a_rule_with_no_tool_filter_matches_any_tool(self) -> None:
        rule = BY_ID["shell-working-directory-exists"]
        assert rule.tools == ()
        assert rule.matches_tool("anything")

    def test_apply_rule_returns_nothing_for_the_wrong_tool(self) -> None:
        rule = BY_ID["file-edit-target-exists"]
        assert apply_rule(rule, Step(0, "bash", {"path": "x.txt"})) == []
