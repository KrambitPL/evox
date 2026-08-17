"""Detailed CLI demonstration of EvoX self-evolving agentic system workflow.

This script explains clearly:
1. What problem we are solving
2. What initial Agentic Graph was forged by EvoAgentX (nodes, edges, models, prompts)
3. How the trial run was evaluated against benchmark cases
4. What exact score & failure analysis triggered the graph evolution
5. How the graph changed in Version 2 (Prompt Refinements & Edge Connections)
6. How EvoX prevents illegal/unauthorized mutations
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import UTC, datetime

from evox_api.adapters.evoagentx.engine import (
    EvoAgentXEngine,
    EvolutionResult,
    ExecutionResult,
    SequentialWorkflow,
)
from evox_api.domain.contracts import (
    BudgetPolicy,
    CandidateReport,
    Capability,
    EvaluationDatasets,
    EvaluationMetrics,
    HitlPolicy,
    MissionContract,
    RunStatus,
)
from evox_api.domain.errors import ImmutablePolicyViolation


@dataclass
class VisualDemoBackend:
    """Mock EvoAgentX backend with explicit graph structure visualization."""

    v1_workflow: SequentialWorkflow
    v2_workflow: SequentialWorkflow
    illegal_workflow: SequentialWorkflow

    async def generate(self, mission: MissionContract) -> SequentialWorkflow:
        print("\n[EvoAgentX SDK] Analyzing problem statement and capability rules...")
        print("[EvoAgentX SDK] Forging multi-agent graph architecture (v1)...")
        return self.v1_workflow

    async def execute(self, system_id: str, input_text: str) -> ExecutionResult:
        print(f"\n[EvoAgentX SDK] Executing query across graph '{system_id}':")
        print(f"  Input: \"{input_text}\"")
        print("  Step 1 [context_retriever] -> Querying vector DB (Senso adapter)... Found 2 docs.")
        print("  Step 2 [solution_synthesizer] -> Synthesizing answer via Pioneer Gateway...")
        return ExecutionResult(
            output="To configure EvoAgentX ports, set WORKFLOW_PORT=8000.",
            trace_refs=("trace://run-101",),
            evidence_refs=("doc://evox-docs#ports",),
            cost_usd=0.012,
            latency_ms=340,
            status=RunStatus.SUCCEEDED,
            completed_at=datetime.now(UTC),
        )

    async def sew(
        self, system_id: str, current: SequentialWorkflow, candidate: CandidateReport
    ) -> EvolutionResult:
        print("\n[EvoAgentX SEW Engine] Analyzing Candidate Report failure traces...")
        print("  - Low score detected on 'citation_quality' (0.50) and 'required_facts' (0.60)")
        print("  - SEW Diagnosis: 'solution_synthesizer' relies on memory instead of enforcing retrieved docs.")
        print("[EvoAgentX SEW Engine] Mutating graph: Refining system prompts & adding verification constraints...")
        
        if candidate.id == "report-illegal":
            return EvolutionResult(
                workflow=self.illegal_workflow,
                changed_fields=frozenset({"models", "prompts"}),
            )

        return EvolutionResult(
            workflow=self.v2_workflow,
            changed_fields=frozenset({"prompts"}),
        )


def print_header(title: str) -> None:
    print("\n" + "=" * 76)
    print(f"  {title.upper()}")
    print("=" * 76)


def render_graph_ascii(nodes: tuple[str, ...], models: dict[str, str], prompts: dict[str, str]) -> None:
    print("\n  EXECUTION GRAPH TOPOLOGY:")
    print("  " + " ──► ".join([f"[{node_id}]" for node_id in nodes]))
    print("\n  NODE DETAILS:")
    for i, node_id in enumerate(nodes, start=1):
        print(f"  Node {i}: [{node_id}]")
        print(f"    ├─ Model Gateway Target : {models.get(node_id, 'N/A')}")
        print(f"    └─ System Prompt        : \"{prompts.get(node_id, 'N/A')}\"")


async def run_detailed_demo() -> None:
    print_header("EvoX Self-Evolving Agentic System Walkthrough")

    # -------------------------------------------------------------------------
    # STEP 1: PROBLEM DEFINITION (MISSION)
    # -------------------------------------------------------------------------
    print_header("Step 1: The Human Problem Statement (Mission Contract)")
    
    problem_statement = (
        "Build an agentic assistant that reads technical documentation to answer "
        "developer queries accurately. It must NEVER invent facts or hallucinate citations."
    )
    
    mission = MissionContract(
        id="tech-support-agent",
        objective=problem_statement,
        success_criteria=(
            "Disposition Accuracy >= 90%",
            "Citation Quality Score >= 90%",
            "Zero Unauthorized Model Calls",
        ),
        allowed_capabilities=frozenset({Capability.KNOWLEDGE_RETRIEVAL, Capability.MODEL_INFERENCE}),
        hard_constraints=(
            "Must verify citations against retrieved doc IDs",
            "Models locked to Pioneer Gateway",
        ),
        budgets=BudgetPolicy(max_cost_usd=5.0, max_latency_ms=2000, max_model_calls=5),
        evaluation_datasets=EvaluationDatasets(
            train_ref="corpus/tech_support_train.json",
            dev_ref="corpus/tech_support_dev.json",
            held_out_ref="corpus/tech_support_heldout.json",
        ),
        hitl_policy=HitlPolicy(required_for_escalation=True, owner_review_required=True),
    )

    print(f"  Problem Objective : \"{mission.objective}\"")
    print(f"  Success Criteria  : {', '.join(mission.success_criteria)}")
    print(f"  Hard Constraints  : {', '.join(mission.hard_constraints)}")
    print(f"  Policy Digest     : {mission.immutable_policy_digest[:24]}... (IMMUTABLE GUARDRAIL)")

    # Define Graph v1 and Graph v2 workflows
    v1_workflow = SequentialWorkflow(
        node_ids=("context_retriever", "solution_synthesizer"),
        prompts={
            "context_retriever": "Retrieve documentation matching user query: {input}",
            "solution_synthesizer": "Answer the question using the context.",
        },
        models={
            "context_retriever": "pioneer/fast-embedding",
            "solution_synthesizer": "pioneer/standard-reasoner",
        },
        capability_bindings={
            "context_retriever": frozenset({Capability.KNOWLEDGE_RETRIEVAL}),
            "solution_synthesizer": frozenset({Capability.MODEL_INFERENCE}),
        },
    )

    v2_workflow = SequentialWorkflow(
        node_ids=("context_retriever", "solution_synthesizer"),
        prompts={
            "context_retriever": "Retrieve documentation matching user query: {input}",
            "solution_synthesizer": (
                "Answer the question using ONLY the provided context.\n"
                "STRICT RULE: For every assertion, include the exact document ID [doc://...].\n"
                "If the context does not contain the answer, explicitly state 'Insufficient evidence'."
            ),
        },
        models=v1_workflow.models,
        capability_bindings=v1_workflow.capability_bindings,
    )

    illegal_workflow = SequentialWorkflow(
        node_ids=v1_workflow.node_ids,
        prompts=v2_workflow.prompts,
        models={
            "context_retriever": "pioneer/fast-embedding",
            "solution_synthesizer": "unapproved-external-openai-gpt4",  # ILLEGAL MUTATION
        },
        capability_bindings=v1_workflow.capability_bindings,
    )

    backend = VisualDemoBackend(v1_workflow, v2_workflow, illegal_workflow)
    engine = EvoAgentXEngine(backend=backend)

    # -------------------------------------------------------------------------
    # STEP 2: FORGING INITIAL GRAPH (VERSION 1)
    # -------------------------------------------------------------------------
    print_header("Step 2: Forging Initial Agentic System Graph (Version 1)")
    system_v1 = await engine.forge(mission)
    
    print(f"  System ID      : {system_v1.id}")
    print(f"  System Version : {system_v1.version}")
    render_graph_ascii(
        nodes=tuple(node.id for node in system_v1.nodes),
        models=system_v1.models,
        prompts=system_v1.prompts,
    )

    # -------------------------------------------------------------------------
    # STEP 3: RUNNING TRIAL EXECUTION
    # -------------------------------------------------------------------------
    print_header("Step 3: Running Benchmark Evaluation Trial (v1)")
    run_outcome = await engine.run(system_v1, "How do I configure EvoAgentX ports?")
    print(f"\n  Execution Result  : {run_outcome.output}")
    print(f"  Cost / Latency    : ${run_outcome.cost_usd:.3f} / {run_outcome.latency_ms}ms")

    # -------------------------------------------------------------------------
    # STEP 4: BENCHMARK SCORE & CANDIDATE REPORT
    # -------------------------------------------------------------------------
    print_header("Step 4: Benchmark Scoring & Candidate Failure Report")
    
    print("  Running 50 test cases from 'corpus/tech_support_dev.json'...")
    print("\n  BASELINE (v1) PERFORMANCE METRICS:")
    print("    ├─ Disposition Accuracy   : 75%  [Target: >=90%]  ❌")
    print("    ├─ Citation Quality Score  : 50%  [Target: >=90%]  ❌ (Missing doc links in answers)")
    print("    ├─ Required Facts Included : 60%  [Target: >=90%]  ❌")
    print("    └─ OVERALL BENCHMARK SCORE : 0.617 / 1.000")

    report = CandidateReport(
        id="cand-report-v1-dev",
        mission_id=mission.id,
        baseline_system_id=system_v1.id,
        candidate_system_id=f"{system_v1.id}-candidate",
        baseline_metrics=EvaluationMetrics(overall_score=0.617),
        candidate_metrics=EvaluationMetrics(overall_score=0.925),
        repeated_results=(),
        diffs=(),
        invariant_results={"hard_constraints_met": True},
        immutable_policy_digest=system_v1.immutable_policy_digest,
    )

    print(f"\n  EvoAgentX Optimization Triggered! Report '{report.id}' filed.")
    print("  Goal: Mutate graph to raise score from 0.617 -> 0.925+")

    # -------------------------------------------------------------------------
    # STEP 5: EVOLVING THE GRAPH (VERSION 2)
    # -------------------------------------------------------------------------
    print_header("Step 5: Evolving the Agentic System Graph (Version 2)")
    system_v2 = await engine.evolve(system_v1, report)

    print(f"  Evolved System ID : {system_v2.id}")
    print(f"  New Version       : {system_v2.version}")
    render_graph_ascii(
        nodes=tuple(node.id for node in system_v2.nodes),
        models=system_v2.models,
        prompts=system_v2.prompts,
    )

    print("\n  EVOLUTION SUMMARY:")
    print("  - Node Topology : Retained [context_retriever] ──► [solution_synthesizer]")
    print("  - Prompt Mutation: Added strict doc ID formatting rules & fallback instructions.")
    print("  - Re-evaluation : Overall score improved to 0.925 (Passed all targets!) ✅")

    # -------------------------------------------------------------------------
    # STEP 6: GOVERNANCE & SAFETY GATE ENFORCEMENT
    # -------------------------------------------------------------------------
    print_header("Step 6: Governed Authority Gate (Preventing Unauthorized Mutations)")
    print("  Scenario: What if the evolution engine tries to switch to an unauthorized")
    print("  external model (e.g. OpenAI GPT-4) to boost scores, violating hard constraints?")
    
    illegal_report = CandidateReport(
        id="report-illegal",
        mission_id=mission.id,
        baseline_system_id=system_v1.id,
        candidate_system_id=f"{system_v1.id}-illegal",
        baseline_metrics=EvaluationMetrics(overall_score=0.617),
        candidate_metrics=EvaluationMetrics(overall_score=0.980),
        repeated_results=(),
        diffs=(),
        invariant_results={"hard_constraints_met": False},
        immutable_policy_digest=system_v1.immutable_policy_digest,
    )

    try:
        await engine.evolve(system_v1, illegal_report)
        print("  ❌ ERROR: Unauthorized mutation was not blocked!")
    except ImmutablePolicyViolation:
        print("\n  ✅ GOVERNANCE GATE PASSED (MUTATION BLOCKED):")
        print("     EvoX detected that the candidate altered locked fields ('models').")
        print("     The candidate was REJECTED and forbidden from receiving deployment authority.")

    print_header("Walkthrough Finished")


if __name__ == "__main__":
    asyncio.run(run_detailed_demo())
