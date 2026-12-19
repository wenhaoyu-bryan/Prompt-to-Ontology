"""Project only captured GitHub inputs. A run for a different commit is not a matching run."""

from release_readiness.service import VERSION_KEYS, Job, Run, _matching_run

from .projection import fact, key, link, link_type, trace


def project(package, decision):
    inputs = package.inputs
    capture, policy = inputs.capture, inputs.policy
    commit, rules = key("GitCommit", capture.commit), key("Policy", policy.policy_id)
    run = capture.run
    definitions, nodes, edges = [], [], []
    for kind, model, pk, fields, file in [
        ("GitCommit", type(capture), "commit", ("commit", "repository", "captured_at", "main_sha", "versions",
                                                "tags", "legacy_tags", "published", "protected_checks"), "evidence.json"),
        ("Policy", type(policy), "policy_id", tuple(type(policy).model_fields), "policy.json"),
    ]:
        definitions.append(definition(kind, model, pk, fields, file))
    definitions += [definition("Run", Run, "id", [k for k in Run.model_fields if k != "jobs"], "evidence.json", "run."),
                    definition("Job", Job, "id", Job.model_fields, "evidence.json", "run.jobs[].")]
    nodes.extend([
        fact("GitCommit", capture.commit, capture.model_dump(mode="json", exclude={"run"}),
             [dict(source="evidence.json", locator=capture.commit)]),
        fact("Policy", policy.policy_id, policy.model_dump(mode="json"),
             [dict(source="policy.json", locator=policy.policy_id)]),
    ])
    edges.append(link("governed_by", commit, rules))
    relations = [
        link_type("governed_by", "GitCommit", "Policy", "MANY_TO_ONE", join="repository = repository"),
        link_type("checked_by", "GitCommit", "Run", "ONE_TO_MANY", join="commit = run.head_sha"),
        link_type("has_job", "Run", "Job", "ONE_TO_MANY", join="run.jobs[]"),
    ]
    if run:
        rid = key("Run", run.id)
        nodes.append(fact("Run", run.id, run.model_dump(exclude={"jobs"}),
                          [dict(source="evidence.json", locator="run")]))
        if run.head_sha == capture.commit:
            edges.append(link("checked_by", commit, rid))
        for i, job in enumerate(run.jobs):
            nodes.append(fact("Job", job.id, job.model_dump(),
                              [dict(source="evidence.json", locator=f"run.jobs[{i}]")]))
            edges.append(link("has_job", rid, key("Job", job.id)))
    return dict(schema=dict(object_types=definitions, link_types=relations), nodes=nodes, links=edges,
                decision=decision_trace(inputs, decision, commit, rules) if decision else None)


def definition(name, model, pk, fields, source, prefix=""):
    schema = model.model_json_schema()["properties"]
    properties = []
    for field in fields:
        spec = schema[field]
        spec = spec.get("anyOf", [spec])[0]
        properties.append(dict(name=field, source=prefix + field, type=spec.get("format", spec.get("type")),
                               required=model.model_fields[field].is_required()))
    return dict(name=name, source=source, id_field=pk, properties=properties)


def decision_trace(inputs, row, commit, policy):
    capture = inputs.capture
    run = _matching_run(inputs)
    run_refs = [key("Run", run.id)] if run else []
    jobs = {job.name: job for job in run.jobs} if run else {}

    def observed(name):
        if name.startswith("check:"):
            job = jobs.get(name[6:])
            return (dict(status=job.status, conclusion=job.conclusion), [*run_refs, key("Job", job.id), policy]) if job else (
                dict(job=None), [*run_refs, policy])
        if name == "main_push_ci":
            return dict(conclusion=run.conclusion if run else None, status=run.status if run else None), [commit, policy, *run_refs]
        if name in VERSION_KEYS:
            return {name: capture.versions.get(name), "VERSION": row.version}, [commit]
        if name == "main_head":
            return dict(main_sha=capture.main_sha, commit=capture.commit), [commit]
        if name == "protected_checks":
            return dict(protected_checks=capture.protected_checks, required_checks=inputs.policy.required_checks), [commit, policy]
        return dict(version=row.version, tag_object=row.evidence.tag_object, release_url=row.evidence.release_url,
                    tag_detail=row.evidence.tag_detail), [commit]

    return trace(row, "GitCommit", observed, dict(repository=[policy], version=[commit], required_check_count=[policy],
                                                  ci_attempt=run_refs, capture_age_minutes=[commit]))
