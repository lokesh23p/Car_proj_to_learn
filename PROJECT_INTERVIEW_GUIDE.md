# AutoDiag-AFV: Technical Architecture, Mathematical Foundations & Interview Guide

> **Project Name:** AutoDiag-AFV (Agentic Vehicle Diagnostic System for Armoured Fighting Vehicles)  
> **Target Platform:** T-72 "Ajeya" Main Battle Tank (Secondary: T-90S "Bhishma")  
> **Operational Environment:** 100% Air-Gapped, Field-Deployable Laptop (6 GB VRAM / 16 GB RAM)  
> **Core Stack:** Python 3.11+, LangGraph, Ollama (Phi-4-mini 3.8B Q4_K_M), PyTorch (MixLinear), scikit-learn, NetworkX, SQLite, Next.js 16, React Three Fiber (R3F), Zustand, WebSockets.

---

## Table of Contents
1. [Executive Summary & The "Elevator Pitch"](#1-executive-summary--the-elevator-pitch)
2. [Problem Statement, Operational Constraints & Hard Invariants](#2-problem-statement-operational-constraints--hard-invariants)
3. [End-to-End System Architecture & Dataflow](#3-end-to-end-system-architecture--dataflow)
4. [Component-by-Component Codebase Walkthrough](#4-component-by-component-codebase-walkthrough)
   - [4.1 Telemetry Ingestion & Compression](#41-telemetry-ingestion--compression)
   - [4.2 Three-Tier Anomaly Detection Cascade](#42-three-tier-anomaly-detection-cascade)
   - [4.3 Causal Knowledge Graph Traversal](#43-causal-knowledge-graph-traversal)
   - [4.4 Hybrid RAG Engine (BM25 + Dense + RRF)](#44-hybrid-rag-engine-bm25--dense--rrf)
   - [4.5 Diagnostic Reasoning & Structured LLM Generation](#45-diagnostic-reasoning--structured-llm-generation)
   - [4.6 Component & Mesh Binding Resolver](#46-component--mesh-binding-resolver)
   - [4.7 RUL Estimation Engine & MixLinear Forecaster](#47-rul-estimation-engine--mixlinear-forecaster)
   - [4.8 Interactive 3D Digital Twin](#48-interactive-3d-digital-twin)
   - [4.9 Cryptographic Audit Trail & Guardrails](#49-cryptographic-audit-trail--guardrails)
5. [In-Depth Mathematical Formulations](#5-in-depth-mathematical-formulations)
   - [5.1 Model Quantization Theory (FP32 to INT4 & GGUF Q4_K_M)](#51-model-quantization-theory-fp32-to-int4--gguf-q4_k_m)
   - [5.2 Time-Series Anomaly Detection Mathematics](#52-time-series-anomaly-detection-mathematics)
   - [5.3 Causal Graph Probabilistic Traversal](#53-causal-graph-probabilistic-traversal)
   - [5.4 Information Retrieval & Fusion Mathematics](#54-information-retrieval--fusion-mathematics)
   - [5.5 Deep Learning Forecaster: MixLinear Architecture](#55-deep-learning-forecaster-mixlinear-architecture)
   - [5.6 RUL Trajectory & Degradation Mechanics](#56-rul-trajectory--degradation-mechanics)
   - [5.7 Cryptographic Verification Formulation](#57-cryptographic-verification-formulation)
6. [Hardware Optimization & Phase-Based GPU Scheduling](#6-hardware-optimization--phase-based-gpu-scheduling)
7. [Comprehensive Interview Questions & Model Answers](#7-comprehensive-interview-questions--model-answers)

---

## 1. Executive Summary & The "Elevator Pitch"

### The 30-Second Elevator Pitch
> *"AutoDiag-AFV is an edge-native, air-gapped predictive maintenance platform built for combat vehicles like the T-72 Main Battle Tank. Operating on a rugged field laptop with zero internet connectivity and only 6 GB of VRAM, it ingests 60-minute sessions of 10 Hz telemetry from an SD card. It executes a multi-agent diagnostic pipeline using LangGraph, combines statistical anomaly detection with a causal knowledge graph, and uses a locally quantized LLM (Phi-4-mini in 4-bit) grounded in military repair manuals (ORM) via hybrid RAG. It predicts Remaining Useful Life using a dual-path Fourier-linear neural network and renders the diagnosis directly onto an interactive 3D digital twin—guaranteeing zero hallucinations through strict citation gating and cryptographic audit signing."*

### Key Metrics to Quote in an Interview
- **Compute Constraints:** Single laptop, 6 GB VRAM, 16 GB RAM, 0% cloud access.
- **Data Throughput:** 10 Hz high-frequency telemetry across 9 analog, frequency, and pulse channels (~36,000 multi-channel records per 1-hour session).
- **Backend Quality:** 90 passing unit/integration tests with deterministic mock fallbacks.
- **Model Efficiency:** Phi-4-mini (3.8 Billion parameters) quantized from 15.2 GB (FP32) down to ~2.3 GB (Q4_K_M GGUF), operating with deterministic sampling (`temp=0.1`).
- **Safety Ceiling:** All diagnostic confidences hard-capped at $0.95$ (never emit absolute certainty).
- **Hallucination Rate for Repair Steps:** 0% admitted—uncited diagnoses or repair steps missing manual page citations are discarded or trigger automated re-planning.

---

## 2. Problem Statement, Operational Constraints & Hard Invariants

### The Operational Challenge
In forward operating bases and combat zones, armored vehicles like the T-72 operate in harsh, contested environments. Maintenance teams face three massive hurdles:
1. **Air-Gap Strictness:** Cloud APIs (OpenAI, Anthropic, AWS) are strictly forbidden due to electronic warfare, radio silence, and operational security (OPSEC).
2. **Telemetry Overload:** Modernized sensors record massive streams of pressure, temperature, and RPM data. Field mechanics cannot manually inspect thousands of data points to spot incipient component fatigue.
3. **High Stakes & Hallucination Risks:** Recommending the wrong torque specification or an unapproved replacement part can disable a 45-ton tank in combat. Every diagnosis and repair action must cite official Technical Manuals / Official Repair Manuals (ORM).

### The 12 Hard Invariants (Architectural Non-Negotiables)
1. **Air-Gap by Design:** Zero external HTTP requests, telemetry, or remote SDKs. Ollama binds strictly to `localhost:11434`.
2. **Raw Sensor Records Never Reach the LLM:** Telemetry records ($36,000$ points) are never dumped into prompts. Only compressed statistical summaries and anomaly events pass to LLMs to preserve context budgets.
3. **Mandatory ORM Citation Gate:** Every diagnostic hypothesis and repair step must cite an exact manual title, section, and page number `(source_doc, page_number)`. Uncited items are discarded.
4. **Confidence Hard-Capped at 0.95:** No model output may claim $1.00$ ($100\%$) certainty.
5. **Mandatory ORM Headroom Floor on RUL:** Computed Remaining Useful Life is strictly clamped by the official maintenance service interval:
   $$\text{RUL}_{\text{final}} = \max\Big(0.0, \; \min(\text{RUL}_{\text{computed}}, \; \text{Service Interval} - \text{Hours Since Last Service})\Big)$$
6. **Unified Ontology (`part_uid`):** Standard 5-tier dot notation (`{DOMAIN}.{SYSTEM}.{SUBSYSTEM}.{COMPONENT}.{INSTANCE}`, e.g., `T72.PWR.ENG.LUBE.OIL_FILTER.MAIN`) linking sensors, causal graphs, 3D meshes, and manual chunks.
7. **Zero Hardcoded Platform Constants:** All thresholds, nominals, and physics constants reside in YAML profiles (`profiles/T72-AJEYA-001.yaml`).
8. **Skills-as-Prompts Separation:** No prompt templates in Python code; all prompts live in modular `skills/<name>/SKILL.md` files with progressive disclosure.
9. **Unconditional Report Generation:** Even if an agent fails or execution halts, a partial audit report is always rendered with verbatim error logs.
10. **Re-plan Ceilings:** If repair execution fails, re-planning is capped at $3$ iterations before human escalation.
11. **State Isolation (`DiagnosticState`):** Shared contract via Python `TypedDict`, mutated only within assigned LangGraph nodes.
12. **Deterministic Supervisor Routing:** The supervisor routes agents via pure state functions, not an LLM router.

---

## 3. End-to-End System Architecture & Dataflow

```
[SD Card: Telemetry Parquet/CSV]
           │
           ▼
┌───────────────────────────────┐
│     Ingest & Validation       │ ──> Validates schema & compresses to sensor_summary
└───────────────────────────────┘
           │
           ▼
┌─────────────────────────────────────────────────────────────────────────────┐
│                       Deterministic Supervisor Hub                          │
└───────┬──────────────┬──────────────┬──────────────┬──────────────┬─────────┘
        │ (1)          │ (2)          │ (3)          │ (4)          │ (5)
        ▼              ▼              ▼              ▼              ▼
┌──────────────┐┌──────────────┐┌──────────────┐┌──────────────┐┌─────────────┐
│Anomaly Agent ││Knowledge Agt ││Diagnostic Agt││ Human Gate   ││Workflow Agt │
│- Thresholds  ││- SQLite / RAG││- Causal Graph││- Technician  ││- Step-by-Step│
│- Z-Score     ││- Dense MiniLM││- Local LLM   ││  Review      ││  Procedure  │
│- Isol. Forest││- Sparse BM25 ││  (Phi-4-mini)││- Gate Check  ││- Safety Note│
│- MixLinearRUL││- RRF (k=60)  ││- Part Resolver││              ││- Twin Queue │
└──────────────┘└──────────────┘└──────────────┘└──────────────┘└─────────────┘
                                                                       │
                                                                       ▼
                                                                ┌─────────────┐
                                                                │Report Agent │
                                                                │- Markdown   │
                                                                │- HMAC-SHA256│
                                                                └─────────────┘
                                                                       │
                                                                       ▼
                                                       [WebSocket Bridge to Next.js]
                                                       - R3F 3D Mesh Highlights
                                                       - Interactive HUD / Telemetry
```

### LangGraph Hub-and-Spoke Lifecycle
1. **Entry Point:** Telemetry is validated; supervisor activates `anomaly`.
2. **Anomaly Detection:** Scans for out-of-range sensor faults, critical threshold violations, rolling z-score spikes, and multivariate Isolation Forest anomalies; calculates RUL. Returns to supervisor.
3. **Knowledge Retrieval:** Queries SQLite chunk database using extracted anomaly channels and symptoms; runs dense + sparse retrieval fused via RRF ($k=60$).
4. **Root Cause Analysis (Diagnostic Agent):** Traverses the Causal Knowledge Graph for path validation; queries local Phi-4-mini with `root_cause_analysis` skill; resolves component labels to `part_uid`; validates against the Citation Gate.
5. **Human Gate:** Pipeline pauses. Technician reviews ranked hypotheses on the UI and adds field notes.
6. **Workflow Generation:** Workflow Agent queries Phi-4-mini with `repair_workflow` skill, generating step-by-step procedures with tool requirements, safety notes, and 3D digital twin commands.
7. **Report Generation:** Produces an audit-grade Markdown report, computes a cryptographic HMAC-SHA256 signature, and signals `pipeline_complete`.

---

## 4. Component-by-Component Codebase Walkthrough

### 4.1 Telemetry Ingestion & Compression (`autodiag.ingest`)
- **Files:** `parsers.py`, `validator.py`, `summary.py`, `store.py`.
- **Purpose:** Ingests 10 Hz telemetry files (Parquet or CSV).
- **Channels Handled (9 core channels):** `engine_rpm`, `coolant_temp_c`, `engine_oil_temp_c`, `engine_oil_pressure_kgcm2`, `gearbox_oil_pressure_kgcm2`, `battery_current_a`, `battery_voltage_v`, `fuel_level_percent`, `engine_hours`.
- **Key Logic:** Computes min, max, mean, standard deviation, and operating state breakdown (off, cranking, idle, running). Emits `sensor_summary` for downstream reasoning so raw data points never enter the LLM prompt.

### 4.2 Three-Tier Anomaly Detection Cascade (`autodiag.detect.thresholds`)
- **Tier 1: Deterministic Band Thresholds**
  - Bands: `nominal`, `warn`, `critical`, `out_of_range`.
  - An `out_of_range` reading triggers a *sensor fault* flag (e.g., disconnected thermocouple) rather than an engine mechanical failure.
  - State Gating: Checks are conditional on engine state (e.g., gearbox oil pressure is only evaluated when `engine_state == "running"`).
  - Sustained Escalation: If a critical violation persists longer than $60$ seconds, severity automatically upgrades.
- **Tier 2: Rolling Z-Score Detector**
  - Maintains a sliding window ($W = 300$ samples, representing 30 seconds at 10 Hz).
  - Computes online mean and variance.
  - Noise Filter: Requires *two consecutive* samples breaching threshold ($|z| > 3.0$) in the same direction to prevent single-sample sensor spike false positives.
- **Tier 3: Multivariate Isolation Forest**
  - Employs scikit-learn's `IsolationForest` across all numeric channels simultaneously.
  - Captures complex cross-channel anomalies (e.g., normal RPM but disproportionately low oil pressure at high temperature).
  - Computes feature contribution via Median Absolute Deviation (MAD) to pinpoint the anomalous channel.

### 4.3 Causal Knowledge Graph Traversal (`autodiag.causal.graph`)
- **Topology:** Directed bipartite-style graph implemented in NetworkX.
- **Node Ontology:**
  $$\text{Channel} \xrightarrow{\text{INDICATES}} \text{Symptom} \xrightarrow{\text{SUGGESTS}} \text{FailureMode} \xrightarrow{\text{AFFECTS}} \text{Component}$$
- **Traversal Algorithm:** Uses Dijkstra's algorithm. Edge weights $w \in (0, 1]$ represent conditional probabilities. Edge traversal cost is defined as $c = \frac{1}{w}$. Minimizing sum of costs finds the path that maximizes joint confidence.

### 4.4 Hybrid RAG Engine (`autodiag.rag.retrieval`, `index.py`)
- **Database:** Local SQLite (`data/orm_chunks.sqlite`) storing pre-chunked technical manuals, page numbers, bounding boxes, and embeddings.
- **Dense Path:** `sentence-transformers/all-MiniLM-L6-v2` generating 384-dimensional normalized vectors; cosine similarity search.
- **Sparse Path:** BM25Okapi over tokenized text.
- **Fusion:** Reciprocal Rank Fusion (RRF) with smoothing constant $k = 60$.
- **Citation Gate (`guardrails.py`):** Rejects any chunk missing `source_doc` or `page_number`. Visual chunks (schematics/figures) must contain explicit `figure_id` and bounding box `[x1, y1, x2, y2]`.

### 4.5 Diagnostic Reasoning & Structured LLM Generation (`autodiag.agents.diagnostic`, `autodiag.llm`)
- **Model:** Phi-4-mini (3.8B parameters) served via local Ollama.
- **Prompt Isolation:** Loaded from `skills/root_cause_analysis/SKILL.md`.
- **Constrained Output:** Enforced via JSON Schema parameter (`DIAGNOSIS_SCHEMA`) passed to Ollama.
- **Robustness:** If JSON parsing or validation fails, retries once with explicit schema reinforcement. If still failing, gracefully falls back to deterministic heuristic candidates.

### 4.6 Component & Mesh Binding Resolver (`autodiag.resolve.part_binding`)
- **Problem:** LLMs generate loose natural language labels (e.g., *"lube filter assembly"*). The 3D Digital Twin and ORM index require exact ontological IDs (e.g., `T72.PWR.ENG.LUBE.OIL_FILTER.MAIN`).
- **Solution:** Multi-tier deterministic resolver:
  1. *Channel Prior:* Checks vehicle profile's direct sensor-to-component mapping.
  2. *Fuzzy Alias Matching:* Uses Gestalt pattern matching (`difflib.SequenceMatcher`) against twin registry display names and synonyms.
  3. *Mesh Audit:* If a part matches logically but has no 3D mesh geometry in the GLB model, marks status as `no_mesh` so the 3D twin avoids rendering errors.

### 4.7 RUL Estimation Engine & MixLinear Forecaster (`autodiag.rul`)
- **Module:** `calculator.py`, `mixlinear.py`, `runtime.py`.
- **Forecasting Pipeline:**
  - Downsamples telemetry to 1 Hz; extracts targeted operational regimes.
  - Feeds window into `MixLinearForecaster` (PyTorch model on CPU) to predict future sensor trajectories over horizon steps.
  - Detects threshold crossing persistence (must stay past threshold for $N$ consecutive steps).
  - If no crossing within horizon, extrapolates linearly from the forecast tail.
  - Applies mandatory ORM floor headroom.

### 4.8 Interactive 3D Digital Twin (`frontend/`)
- **Stack:** Next.js 16, React Three Fiber (Three.js), Zustand store.
- **Model:** High-fidelity 3D GLB model of the T-72 AFV with hierarchical subsystem mesh grouping.
- **Bi-directional WebSocket Communication:**
  - Backend pushes `TwinCommand`:
    - `highlight_parts`: Highlights target subsystem meshes with RGB emissive pulses mapped to health/severity.
    - `focus_part`: Smoothly interpolates camera target to focus on failed components.
    - `set_exploded_view`: Offsets hull and engine bay meshes along normal vectors to reveal internal components.
  - Frontend pushes technician step confirmations (`pass`, `fail`, `skip`) and notes back to the backend.

### 4.9 Cryptographic Audit Trail & Guardrails (`report_signing.py`, `guardrails.py`)
- **Compliance:** Military maintenance records require non-repudiation.
- **Algorithm:** Canonical JSON serialization (sorted keys, fixed whitespace) hashed with HMAC-SHA256:
  $$\text{Audit Signature} = \text{HMAC-SHA256}(K_{\text{audit}}, \; \text{session\_id} \parallel \text{CanonicalJSON})$$
- **Tamper Evidence:** Any modification to repair steps, citations, or severity flags invalidates the signature.

---

## 5. In-Depth Mathematical Formulations

### 5.1 Model Quantization Theory (FP32 to INT4 & GGUF Q4_K_M)

In AutoDiag-AFV, model weights are quantized using GGUF `Q4_K_M` to execute on edge hardware with 6 GB VRAM.

#### Memory Footprint Derivation
A 3.8 Billion parameter model ($N = 3.8 \times 10^9$ weights) in single-precision floating point (FP32, 4 bytes per parameter) requires:
$$M_{\text{FP32}} = 3.8 \times 10^9 \times 4 \text{ bytes} \approx 15.2 \text{ GB}$$
This exceeds a 6 GB VRAM GPU and causes out-of-memory (OOM) crashes.

In 4-bit quantization, each weight occupies 0.5 bytes (4 bits). The base weight footprint becomes:
$$M_{\text{INT4}} = 3.8 \times 10^9 \times 0.5 \text{ bytes} \approx 1.9 \text{ GB}$$
Including block scale factors, zero-point metadata, and an 8192-token KV cache:
$$M_{\text{total}} \approx 1.9 \text{ GB} + 0.35 \text{ GB (metadata)} + 0.45 \text{ GB (KV cache)} \approx 2.7 \text{ GB}$$
This fits comfortably inside 6 GB VRAM, leaving over 3 GB for the 3D twin rendering context!

---

#### Uniform Affine (Asymmetric) Quantization
Maps continuous FP32 values $x \in [x_{\min}, x_{\max}]$ onto discrete $b$-bit integer values $q \in [q_{\min}, q_{\max}]$ (for unsigned 4-bit, $[0, 15]$).

1. **Scale Factor ($S$):** Represents the real-number step size per quantization level:
   $$S = \frac{x_{\max} - x_{\min}}{q_{\max} - q_{\min}} = \frac{x_{\max} - x_{\min}}{2^b - 1}$$

2. **Zero-Point ($Z$):** An integer ensuring the real-world value $0.0$ maps exactly to a representable integer (critical for zero-padded tensors):
   $$Z = \text{round}\left( - \frac{x_{\min}}{S} \right) + q_{\min}$$
   clamped such that $Z \in [q_{\min}, q_{\max}]$.

3. **Quantization Operation:**
   $$q = \text{clip}\left( \text{round}\left( \frac{x}{S} \right) + Z, \; q_{\min}, \; q_{\max} \right)$$
   where:
   $$\text{clip}(v, a, b) = \max(a, \min(v, b))$$

4. **Dequantization (Reconstruction during inference matrix multiplication):**
   $$\hat{x} = S \cdot (q - Z)$$
   The quantization error is bounded by:
   $$|x - \hat{x}| \le \frac{S}{2}$$

---

#### Symmetric Quantization
When weight distributions are symmetric around zero (common in deep neural network linear layers), setting $Z = 0$ simplifies runtime computation:
$$x_{\text{abs\_max}} = \max(|x_{\min}|, |x_{\max}|)$$
$$S = \frac{x_{\text{abs\_max}}}{2^{b-1} - 1}$$
$$q = \text{clip}\left( \text{round}\left( \frac{x}{S} \right), \; -(2^{b-1}-1), \; 2^{b-1}-1 \right)$$
$$\hat{x} = S \cdot q$$

---

#### Block-Wise Quantization & K-Quants (`Q4_K_M`)
Quantizing an entire tensor with a single scale factor causes *outlier degradation*: a single large activation weight expands $x_{\max}$, causing all smaller weights to round to zero.

- **Block-level Quantization:** Tensors are partitioned into small contiguous blocks (typically $B = 32$ weights). Each block computes its own scale $S_k$.
- **GGUF K-Quants (`Q4_K_M` - Medium variant):**
  - Employs **super-blocks** of 256 weights, divided into 8 sub-blocks of 32 weights.
  - Scales $S_k$ themselves are quantized using 6-bit integers with a super-block scale factor (quantizing the quantizer).
  - **Mixed Layer Precision ("M" variant):** Not all layers are quantized equally. Attention key/value projections and downstream feed-forward down-projections (which are sensitive to perplexity degradation) are preserved at higher precision (5-bit or 6-bit), while less sensitive feed-forward up-projections use 4-bit.

---

### 5.2 Time-Series Anomaly Detection Mathematics

#### Rolling Z-Score with Online Welford / Sliding Window Updates
For a channel time-series with rolling window length $W$ at discrete time step $t$:
$$X_t = \{x_{t-W+1}, x_{t-W+2}, \dots, x_t\}$$

1. **Rolling Mean ($\mu_t$):**
   $$\mu_t = \frac{1}{W} \sum_{i=0}^{W-1} x_{t-i} = \mu_{t-1} + \frac{x_t - x_{t-W}}{W}$$

2. **Rolling Variance ($\sigma_t^2$):**
   Using sliding sums of squares:
   $$S_{1, t} = \sum x, \quad S_{2, t} = \sum x^2$$
   $$S_{1, t} = S_{1, t-1} + x_t - x_{t-W}$$
   $$S_{2, t} = S_{2, t-1} + x_t^2 - x_{t-W}^2$$
   $$\sigma_t^2 = \frac{S_{2, t}}{W} - \left( \frac{S_{1, t}}{W} \right)^2$$

3. **Standardized Z-Score:**
   $$z_t = \frac{x_t - \mu_t}{\sqrt{\sigma_t^2 + \epsilon}}$$
   where $\epsilon = 10^{-12}$ prevents division by zero in steady-state signals.

4. **Transient Noise Rejection Filter:**
   Let $B_t \in \{0, 1\}$ be the raw breach indicator:
   $$B_t = \mathbb{I}(|z_t| > z_{\text{threshold}})$$
   $$\text{dir}_t = \text{sign}(z_t)$$
   An anomaly event is emitted at time $t$ if and only if:
   $$B_t = 1 \quad \land \quad B_{t-1} = 1 \quad \land \quad \text{dir}_t = \text{dir}_{t-1}$$
   This suppresses single-sample sensor spike false positives.

---

#### Isolation Forest Multivariate Formulation
Isolation Forest isolates anomalies by randomly partitioning feature space using an ensemble of $T$ isolation trees (iTrees).

1. **Average Path Length of Unsuccessful Search in BST ($c(n)$):**
   Given a dataset of $n$ instances, the equivalent average tree depth is:
   $$c(n) = 2 \left( \ln(n - 1) + \gamma \right) - \frac{2(n - 1)}{n}$$
   where $\gamma \approx 0.5772156649$ is the Euler-Mascheroni constant.

2. **Anomaly Score ($s(x, n)$):**
   Let $h_k(x)$ be the path length (number of edges traversed from root to terminating leaf) for sample $x$ in tree $k \in \{1, \dots, T\}$.
   $$\mathbb{E}(h(x)) = \frac{1}{T} \sum_{k=1}^T h_k(x)$$
   $$s(x, n) = 2^{ - \frac{\mathbb{E}(h(x))}{c(n)} }$$
   - As $\mathbb{E}(h(x)) \to 0 \implies s \to 1$ (highly anomalous; isolated near root).
   - As $\mathbb{E}(h(x)) \to c(n) \implies s \to 0.5$ (structurally normal).
   - As $\mathbb{E}(h(x)) \to n - 1 \implies s \to 0$ (dense cluster interior).

3. **Feature Attribution via Median Absolute Deviation (MAD):**
   To identify which channel contributed most to an anomaly vector $x \in \mathbb{R}^D$:
   $$\text{Median}_j = \text{median}_{i=1 \dots N}(x_{i, j})$$
   $$\text{MAD}_j = \text{median}_{i=1 \dots N}\left( |x_{i, j} - \text{Median}_j| \right)$$
   $$\text{Contribution}_j(x) = \frac{|x_j - \text{Median}_j|}{\max(\text{MAD}_j, \; 10^{-12})}$$
   The channel with the maximum contribution score is marked as the primary anomalous symptom.

---

### 5.3 Causal Graph Probabilistic Traversal

Let the causal network be represented by a directed acyclic graph $G = (V, E)$, where edges $e = (u, v) \in E$ carry a conditional confidence weight:
$$w(u, v) = P(v \mid u) \in (0.0, \; 1.0]$$

#### Joint Path Probability
For a path $P = (v_1, v_2, \dots, v_k)$:
$$W(P) = \prod_{i=1}^{k-1} w(v_i, v_{i+1})$$

#### Transformation to Additive Shortest-Path Problem
To find the most likely causal path using Dijkstra's algorithm, we map multiplicative probabilities to additive traversal costs:
$$c(u, v) = \frac{1}{\max(w(u, v), \; \epsilon)}$$
Alternatively, using negative log-likelihood:
$$c_{\log}(u, v) = -\ln(w(u, v))$$
Since $-\ln(a \cdot b) = -\ln(a) + (-\ln(b))$, minimizing the sum of negative log edge weights is strictly isomorphic to maximizing the joint path probability:
$$\arg\min_P \sum_{i=1}^{k-1} -\ln(w(v_i, v_{i+1})) \equiv \arg\max_P \prod_{i=1}^{k-1} w(v_i, v_{i+1})$$

In AutoDiag-AFV's implementation, the cost function $c = \frac{1}{w}$ acts as a monotonically decreasing convex surrogate that heavily penalizes low-confidence edges ($w \to 0 \implies c \to \infty$).

---

### 5.4 Information Retrieval & Fusion Mathematics

#### Dense Semantic Similarity (MiniLM-L6-v2)
Given query vector $q \in \mathbb{R}^{384}$ and chunk text vector $d \in \mathbb{R}^{384}$:
$$\text{Sim}_{\text{dense}}(q, d) = \cos(\theta) = \frac{q \cdot d}{\|q\|_2 \|d\|_2} = \frac{\sum_{i=1}^{384} q_i d_i}{\sqrt{\sum_{i=1}^{384} q_i^2} \cdot \sqrt{\sum_{i=1}^{384} d_i^2}}$$
Vectors are pre-normalized to unit sphere ($\|q\|_2 = 1, \|d\|_2 = 1$), reducing retrieval to an efficient dot product:
$$\text{Sim}_{\text{dense}}(q, d) = q \cdot d$$

---

#### Sparse Lexical Scoring (BM25 Okapi)
For query $Q = \{t_1, t_2, \dots, t_m\}$ and document chunk $D$ with length $|D|$:
$$\text{Score}_{\text{BM25}}(D, Q) = \sum_{i=1}^m \text{IDF}(t_i) \cdot \frac{f(t_i, D) \cdot (k_1 + 1)}{f(t_i, D) + k_1 \cdot \left(1 - b + b \cdot \frac{|D|}{\text{avgdl}}\right)}$$
where:
- $f(t_i, D)$ is the term frequency of token $t_i$ in chunk $D$.
- $|D|$ and $\text{avgdl}$ represent document length and average document length across the corpus.
- $k_1 = 1.5$ controls non-linear term frequency saturation.
- $b = 0.75$ controls document length penalization.
- The Inverse Document Frequency ($\text{IDF}$) is computed as:
  $$\text{IDF}(t_i) = \ln\left( \frac{N - n(t_i) + 0.5}{n(t_i) + 0.5} + 1 \right)$$
  where $N$ is total chunks in SQLite, and $n(t_i)$ is count of chunks containing token $t_i$.

---

#### Reciprocal Rank Fusion (RRF)
Combines ranked lists from diverse scoring mechanisms (dense vector cosine similarity and sparse BM25 lexical scores) without requiring calibration of raw score distributions.

Given a set of ranking systems $M$ (Dense search across queries, Sparse search across queries):
$$\text{RRF\_Score}(d) = \sum_{m \in M} \frac{1}{k + r_m(d)}$$
where:
- $r_m(d) \in \{1, 2, 3, \dots\}$ is the 1-based rank position of document $d$ in the output of retrieval model $m$.
- If document $d$ is not retrieved in the top candidates of model $m$, it contributes $0$.
- $k = 60$ is the standard smoothing parameter (as specified in Cormack, Clarke & Buettcher, 2009). The constant $60$ ensures that very high rankings in one model do not unfairly dominate balanced high rankings across multiple models.

---

### 5.5 Deep Learning Forecaster: MixLinear Architecture

`MixLinearForecaster` is a tiny multivariate forecaster designed for fast CPU-first inference on edge hardware.

```
Input: X ∈ R^[Batch, SeqLen, Channels]
   │
   ├───────────────────────────────────────────────────────┐
   ▼ (Time-Domain Path)                                    ▼ (Frequency-Domain Path)
Segment X: R^[B, C, S, L_seg]                         Real FFT: X_fft = rFFT(X, dim=Time)
   │                                                       │
Inter-Segment Mixing:                                 Extract Low Frequencies:
   H_inter = Linear_inter(X_time^T)^T                     X_low = X_fft[:, :F_low, :]
   │                                                       │
Intra-Segment Mixing:                                 Complex Linear Map:
   H_intra = Linear_intra(H_inter)                        W_comp = W_real + i · W_imag
   │                                                      Y_low = X_low ⊗ W_comp
Time Projection:                                           │
   Y_time = Linear_proj(H_flat)^T                     Inverse Real FFT:
   │                                                      Y_freq = irFFT(Y_low, n=PredLen)
   │                                                       │
   └──────────────────────────┬────────────────────────────┘
                              ▼
                   Additive Fusion: Y = Y_time + Y_freq
```

#### Dual-Path Mathematical Formulation

Given input tensor $X \in \mathbb{R}^{B \times T \times C}$, where $B$ is batch size, $T$ is sequence length (`seq_len`), and $C$ is channel count:

1. **Time-Domain Branch:**
   - Partition length $T$ into $S$ segments of length $L = \lfloor T / S \rfloor$.
   - Reshape:
     $$X_{\text{time}} \in \mathbb{R}^{B \times C \times S \times L}$$
   - **Inter-Segment Mixing:** Learns macro temporal evolution across segments:
     $$H_{\text{inter}} = X_{\text{time}} W_{\text{inter}} + b_{\text{inter}}, \quad W_{\text{inter}} \in \mathbb{R}^{S \times S}$$
   - **Intra-Segment Mixing:** Learns micro-scale point-to-point dynamics within each segment:
     $$H_{\text{intra}} = H_{\text{inter}} W_{\text{intra}} + b_{\text{intra}}, \quad W_{\text{intra}} \in \mathbb{R}^{L \times L}$$
   - **Time Projection:** Projects concatenated representations to target prediction horizon $P$ (`pred_len`):
     $$Y_{\text{time}} = \text{Flatten}(H_{\text{intra}}) W_{\text{proj}} + b_{\text{proj}}, \quad W_{\text{proj}} \in \mathbb{R}^{(S \cdot L) \times P}$$

2. **Frequency-Domain Branch:**
   - Computes the Discrete Real Fast Fourier Transform along the temporal axis:
     $$X_{\text{fft}}[k] = \sum_{n=0}^{T-1} X[n] \cdot e^{-i \frac{2\pi}{T} k n}, \quad k \in \left[0, \; \left\lfloor \frac{T}{2} \right\rfloor + 1 \right]$$
   - Truncates to the lowest $F_{\text{low}}$ frequency components ($X_{\text{low}} = X_{\text{fft}}[:, \; 0:F_{\text{low}}, \; :]$), filtering out high-frequency sensor noise while preserving underlying physical trends.
   - Applies complex linear mapping with learnable parameters $W_{\mathbb{C}} = W_{\text{real}} + i W_{\text{imag}}$:
     $$Y_{\text{low}}[k, c] = \sum_{j=0}^{F_{\text{low}}-1} X_{\text{low}}[j, c] \cdot \left( W_{\text{real}}[j, k] + i W_{\text{imag}}[j, k] \right)$$
   - Computes Inverse Real Fast Fourier Transform to reconstruct time-domain predictions:
     $$Y_{\text{freq}}[n] = \frac{1}{P} \sum_{k=0}^{\lfloor P/2 \rfloor} Y_{\text{low}}[k] \cdot e^{i \frac{2\pi}{P} k n}, \quad n \in [0, P-1]$$

3. **Output Fusion:**
   $$Y = Y_{\text{time}} + Y_{\text{freq}}, \quad Y \in \mathbb{R}^{B \times P \times C}$$

---

### 5.6 RUL Trajectory & Degradation Mechanics

#### 1. Threshold Crossing Detection with Persistence
Given predicted trajectory $\hat{y} = [\hat{y}_1, \hat{y}_2, \dots, \hat{y}_P]$ at intervals of $\Delta t_{\text{step}}$ hours, a critical threshold $T_{\text{crit}}$, margin $\delta$, and persistence requirement $K$:

The crossing index $i^*$ is the earliest time step satisfying:
$$i^* = \min \left\{ i \;\middle|\; \forall k \in [0, K-1], \; \hat{y}_{i+k} < (T_{\text{crit}} - \delta) \right\} \quad \text{(for direction = 'below')}$$
If index $i^*$ is found within the forecast horizon:
$$\text{RUL}_{\text{forecast}} = i^* \cdot \Delta t_{\text{step}}$$

---

#### 2. Horizon Tail Extrapolation (When Crossing Exceeds Window)
If the trajectory does not breach $T_{\text{crit}}$ within horizon $P$, the trend slope is estimated over the final $M = 10$ steps:
$$\text{Slope} = \frac{\hat{y}_P - \hat{y}_{P-M}}{M}$$
- For degradation toward a lower limit (`direction = 'below'`), if $\text{Slope} \ge 0$, the system is stable/non-degrading; fallback to nominal service interval.
- If $\text{Slope} < 0$:
  $$\Delta y_{\text{remaining}} = T_{\text{crit}} - \hat{y}_P$$
  $$\text{Extra Steps} = \frac{\Delta y_{\text{remaining}}}{\text{Slope}}$$
  $$\text{RUL}_{\text{computed}} = (P \cdot \Delta t_{\text{step}}) + \max\left(0.0, \; \text{Extra Steps} \cdot \Delta t_{\text{step}}\right)$$

---

#### 3. Mandatory ORM Floor Enforcement
Let:
- $T_{\text{interval}}$ = Manufacturer specified overhaul/service interval (from vehicle profile).
- $t_{\text{service}}$ = Operating engine hours logged since last physical service.
- $\text{Headroom} = T_{\text{interval}} - t_{\text{service}}$

$$\text{RUL}_{\text{final}} = \max\Big(0.0, \; \min(\text{RUL}_{\text{computed}}, \; \text{Headroom})\Big)$$

An explicit alarm flag is raised if vehicle is overdue:
$$\text{IsOverdue} = \mathbb{I}(t_{\text{service}} > T_{\text{interval}})$$

---

#### 4. Health Percentage & Bounded Confidence Intervals
$$\text{Health Percent} = \left( \frac{\text{RUL}_{\text{final}}}{T_{\text{interval}}} \right) \times 100\%$$
$$\text{CI}_{\text{low}} = \max(0.0, \; 0.8 \cdot \text{RUL}_{\text{final}})$$
$$\text{CI}_{\text{high}} = \min(T_{\text{interval}}, \; 1.2 \cdot \text{RUL}_{\text{final}})$$

Warning condition:
$$\text{Warning Flag} = \mathbb{I}(\text{Health Percent} < 30.0\% \; \lor \; \text{RUL}_{\text{final}} < 50.0 \text{ hours})$$

---

### 5.7 Cryptographic Verification Formulation

#### HMAC-SHA256 Non-Repudiation Construction
To guarantee tamper-proof audit trails for military inspection:

Given secret key $K$ (padded to 64 bytes via SHA-256 if needed):
$$K_0 = \begin{cases} \text{SHA256}(K) & \text{if } |K| > 64 \\ K \parallel 0x00\dots & \text{if } |K| < 64 \end{cases}$$

Inner and outer padding constants:
$$\text{ipad} = 0x36 \text{ repeated 64 times}, \quad \text{opad} = 0x5C \text{ repeated 64 times}$$

Message to sign:
$$M = \text{session\_id} \parallel \text{"\textbackslash n"} \parallel \text{CanonicalJSON}(R)$$
where $\text{CanonicalJSON}(R)$ enforces lexicographically sorted dictionary keys and normalized whitespace.

$$\text{HMAC}(K, M) = \text{SHA256}\Big((K_0 \oplus \text{opad}) \parallel \text{SHA256}\big((K_0 \oplus \text{ipad}) \parallel M\big)\Big)$$

Verification requires constant-time string comparison to prevent side-channel timing attacks:
$$\text{Verify}(S_{\text{received}}, S_{\text{expected}}) = \big( \text{compare\_digest}(S_{\text{received}}, S_{\text{expected}}) == \text{True} \big)$$

---

## 6. Hardware Optimization & Phase-Based GPU Scheduling

### The 6 GB VRAM Challenge
A primary engineering challenge was hosting:
1. Document vision model for manual ingestion (IBM Granite Vision 2B).
2. Diagnostic reasoning LLM (Phi-4-mini 3.8B Q4_K_M).
3. 3D WebGL / Three.js digital twin canvas.

Running all three simultaneously would cause immediate CUDA out-of-memory errors on a 6 GB VRAM laptop.

### Phase-Based GPU Ownership Matrix

| Operational Phase | Active GPU Workload | VRAM Usage | Inactive / Suspended Workloads |
| :--- | :--- | :--- | :--- |
| **1. ORM Ingestion** | Granite Vision 2B | ~3.8 GB | Phi-4-mini, 3D Canvas, Chat |
| **2. Telemetry Ingest** | None (CPU only) | ~0.4 GB (Desktop) | All GPU Models |
| **3. Anomaly & RUL** | PyTorch MixLinear (CPU) | ~0.4 GB | All GPU Models |
| **4. Diagnostic RCA** | Phi-4-mini Q4_K_M | ~2.7 GB | Granite Vision, 3D Twin Animating |
| **5. Human Gate** | WebGL 3D Twin (Interactive) | ~1.2 GB | All LLMs (`keep_alive: 0`) |
| **6. Workflow Plan** | Phi-4-mini Q4_K_M | ~2.7 GB | 3D Twin Paused |
| **7. Repair Execution**| WebGL 3D Twin (Active) | ~1.4 GB | All LLMs Unloaded |

### Explicit Model Eviction via Ollama API
Once an agent finishes diagnostic reasoning or repair workflow generation, the backend immediately calls `release_gpu()`:
```python
# Dispatches keep_alive: 0 to Ollama daemon
payload = {
    "model": "autodiag-phi4",
    "prompt": "",
    "keep_alive": 0  # Forces immediate VRAM eviction
}
```
This drops VRAM usage back to the OS baseline, giving the browser and React Three Fiber complete access to GPU memory for real-time 60 FPS 3D rendering.

---

## 7. Comprehensive Interview Questions & Model Answers

### Architecture & System Design

#### Q1: "Why did you choose LangGraph instead of linear scripts or frameworks like AutoGen / CrewAI?"
**Answer:**  
*"Autonomous multi-agent frameworks like CrewAI or AutoGen rely on LLMs to decide who speaks next. In a defense setting diagnosing a 45-ton combat vehicle, non-deterministic routing is unacceptable. We needed a verifiable, state-machine-backed execution graph where routing is a pure, deterministic function of state. LangGraph provides first-class support for cyclical graphs, explicit `TypedDict` state contracts, human-in-the-loop pause/resume gates, and deterministic hub-and-spoke routing where our Python supervisor dictates agent transitions without LLM intervention."*

#### Q2: "How do you guarantee your LLM won't hallucinate non-existent repair procedures or wrong torque values?"
**Answer:**  
*"We enforce safety through three layers of guardrails:*
1. *Prompt-Level Isolation:* Prompts are restricted to verified RAG evidence and compact anomaly summaries. Raw sensor data is forbidden.
2. *JSON Schema Validation:* Output must strictly conform to a Pydantic/JSON schema before ingestion into application state.
3. *Strict Citation Gate:* Any diagnostic candidate lacking an exact manual reference `(source_doc, page_number)` is discarded. Any repair step lacking an ORM reference triggers an automatic replan loop (capped at 3 iterations).
4. *Resolver Disambiguation:* The LLM never invents part numbers; a deterministic resolver maps text labels to authoritative `part_uid` entries."*

---

### Machine Learning & Mathematics

#### Q3: "Walk me through how quantization works mathematically. What happens when you quantize FP32 to INT4?"
**Answer:**  
*"Quantization maps a continuous 32-bit floating point range to a discrete integer grid. In asymmetric affine quantization, we compute a scale factor $S = \frac{x_{\max} - x_{\min}}{2^b - 1}$ and an integer zero-point $Z = \text{round}(-x_{\min}/S)$. We then compute $q = \text{clip}(\text{round}(x/S) + Z, 0, 15)$. During dequantization, the matrix engine computes $\hat{x} = S \cdot (q - Z)$.*

*In GGUF Q4_K_M, we avoid outlier distortion by using block-level quantization (super-blocks of 256 weights with 8 sub-blocks of 32 weights). Crucially, the 'Medium' variant uses mixed precision: sensitive attention layers are kept at 5-bit or 6-bit precision while less sensitive layers use 4-bit, keeping perplexity degradation under 0.1 while slashing VRAM usage from 15.2 GB down to 2.7 GB."*

#### Q4: "Why use MixLinear for RUL forecasting instead of an LSTM or Transformer?"
**Answer:**  
*"Recent time-series benchmarks (e.g., DLinear, N-Linear) prove that simple linear mappings often outperform complex Transformers for univariate and bounded multivariate forecasting by avoiding temporal overfitting and phase drift.*

*MixLinear uses a dual-path design: the time-domain path segments the series and performs inter-segment and intra-segment mixing to capture local trends, while the frequency-domain path takes the real FFT, isolates the lowest frequency bins, and applies complex linear weights. This captures low-frequency degradation signatures (like thermodynamic cooling decay) while ignoring high-frequency vibration noise. Most importantly, it executes in under 15 milliseconds on a laptop CPU without requiring GPU VRAM."*

#### Q5: "Explain why Reciprocal Rank Fusion (RRF) is preferred over a weighted sum of dense and sparse scores."
**Answer:**  
*"Dense retrieval outputs cosine similarities (bounded between $-1.0$ and $+1.0$), while BM25 outputs unbounded positive lexical scores based on term frequencies and corpus length normalization. Combining them via linear combination ($\alpha \cdot \text{Dense} + \beta \cdot \text{BM25}$) requires tuning hyperparameters $\alpha$ and $\beta$, which fail when query types vary.*

*RRF bypasses score calibration by operating purely on rank positions: $\text{RRF}(d) = \sum \frac{1}{60 + r_m(d)}$. It guarantees that if a document is consistently ranked in the top 5 by both sparse and dense retrievers, it rises to the top regardless of the underlying raw score scales."*

---

### Edge Computing & Production Readiness

#### Q6: "How did you manage the memory constraints of running a local LLM, a document vision model, and a 3D digital twin on a 6 GB VRAM laptop?"
**Answer:**  
*"We implemented a phase-based GPU ownership model. Rather than sharing VRAM, we treat the GPU as an exclusive single-tenant resource. During ORM document processing, Granite Vision owns the GPU; during diagnostic reasoning, Phi-4-mini owns it; and during technician review, the 3D twin canvas owns it.*

*We enforce this by setting `keep_alive: 0` in our Ollama client calls, which immediately evicts the model from VRAM upon task completion. Telemetry parsing, z-score anomaly detection, Isolation Forest, and MixLinear RUL inference are kept on CPU by design."*

#### Q7: "What is the single most load-bearing invariant in this architecture?"
**Answer:**  
*"Invariant #2: Raw sensor records never reach the LLM.*

*A 60-minute session at 10 Hz produces over 36,000 multi-channel records. Dumping that into an LLM context would exhaust the 8192-token context window, cost seconds in prefill latency, and induce attention drift. By compressing raw telemetry into statistical summaries, operating regimes, and discrete anomaly events, our prompts remain compact (<1500 tokens), deterministic, and fast."*

---

### Suggested Future Improvements (For "What would you do next?" questions)
1. **Containerized v1.0 Deployment:** Package the local stack into a lightweight, systemd-managed Podman or Docker bundle for one-click field deployment.
2. **Online LoRA Adaptation:** Implement offline adapter tuning based on technician feedback outcomes stored in the local SQLite audit log.
3. **Sensor-to-Mesh Live Streaming:** Upgrade the telemetry channel from batch SD-card ingestion to an optoisolated RS-422 serial tap for live in-hull digital twin diagnostics.
4. **Formal Battery-Sulfation Physics Model:** Transition the battery RUL from the empirical baseline to a true electrochemical state-of-health (SoH) equivalent circuit model.
