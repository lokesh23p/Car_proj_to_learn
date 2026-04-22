# Graph Report - .  (2026-04-21)

## Corpus Check
- 105 files · ~72,595 words
- Verdict: corpus is large enough that graph structure adds value.

## Summary
- 1472 nodes · 3652 edges · 70 communities detected
- Extraction: 51% EXTRACTED · 49% INFERRED · 0% AMBIGUOUS · INFERRED: 1786 edges (avg confidence: 0.63)
- Token cost: 0 input · 0 output

## Community Hubs (Navigation)
- [[_COMMUNITY_RAG Ingestion Pipeline|RAG Ingestion Pipeline]]
- [[_COMMUNITY_Agent Framework & LangGraph Engine|Agent Framework & LangGraph Engine]]
- [[_COMMUNITY_Diagnostic Agent & DTC Analysis|Diagnostic Agent & DTC Analysis]]
- [[_COMMUNITY_MCP Servers & Repair Tools|MCP Servers & Repair Tools]]
- [[_COMMUNITY_LLM Router & Cloud Adapters|LLM Router & Cloud Adapters]]
- [[_COMMUNITY_Sensor Agent & WebSocket Bridge|Sensor Agent & WebSocket Bridge]]
- [[_COMMUNITY_OBD-II ELM327 Connector|OBD-II ELM327 Connector]]
- [[_COMMUNITY_Supervisor & Multi-Agent Routing|Supervisor & Multi-Agent Routing]]
- [[_COMMUNITY_Blender 3D Vehicle Parts|Blender 3D Vehicle Parts]]
- [[_COMMUNITY_Core Interfaces & ABCs|Core Interfaces & ABCs]]
- [[_COMMUNITY_Platform Architecture Docs|Platform Architecture Docs]]
- [[_COMMUNITY_DiagnosticState TypedDict|DiagnosticState TypedDict]]
- [[_COMMUNITY_Vehicle Service & Profiles|Vehicle Service & Profiles]]
- [[_COMMUNITY_Plugin Registry & DI|Plugin Registry & DI]]
- [[_COMMUNITY_Manuals MCP Server Tests|Manuals MCP Server Tests]]
- [[_COMMUNITY_Bridge WebSocket Tests|Bridge WebSocket Tests]]
- [[_COMMUNITY_Frontend Chat & Bridge Provider|Frontend Chat & Bridge Provider]]
- [[_COMMUNITY_Blender Asset Pipeline Scripts|Blender Asset Pipeline Scripts]]
- [[_COMMUNITY_OBD Server Integration Tests|OBD Server Integration Tests]]
- [[_COMMUNITY_Workflow Panel UI|Workflow Panel UI]]
- [[_COMMUNITY_3D Scene & Command Consumer|3D Scene & Command Consumer]]
- [[_COMMUNITY_Part Highlighter Component|Part Highlighter Component]]
- [[_COMMUNITY_Vehicle Model & Part Registry|Vehicle Model & Part Registry]]
- [[_COMMUNITY_App Entry & Home Page|App Entry & Home Page]]
- [[_COMMUNITY_DTC Panel Component|DTC Panel Component]]
- [[_COMMUNITY_Gauge Sensor Component|Gauge Sensor Component]]
- [[_COMMUNITY_X-Ray Controller|X-Ray Controller]]
- [[_COMMUNITY_X-Ray Material Shader|X-Ray Material Shader]]
- [[_COMMUNITY_Root Layout|Root Layout]]
- [[_COMMUNITY_Chat Panel|Chat Panel]]
- [[_COMMUNITY_Camera Controller|Camera Controller]]
- [[_COMMUNITY_Exploded View Component|Exploded View Component]]
- [[_COMMUNITY_X-Ray Toggle|X-Ray Toggle]]
- [[_COMMUNITY_Session Store|Session Store]]
- [[_COMMUNITY_Telemetry Store|Telemetry Store]]
- [[_COMMUNITY_Vehicle Manifest & Profile Config|Vehicle Manifest & Profile Config]]
- [[_COMMUNITY_Backend Init|Backend Init]]
- [[_COMMUNITY_Adapter Module Init|Adapter Module Init]]
- [[_COMMUNITY_Agents Module Init|Agents Module Init]]
- [[_COMMUNITY_Agent Skills Init|Agent Skills Init]]
- [[_COMMUNITY_Core Module Init|Core Module Init]]
- [[_COMMUNITY_Memory Interface Rationale A|Memory Interface Rationale A]]
- [[_COMMUNITY_Memory Interface Rationale B|Memory Interface Rationale B]]
- [[_COMMUNITY_Memory Interface Rationale C|Memory Interface Rationale C]]
- [[_COMMUNITY_Tool Interface Rationale|Tool Interface Rationale]]
- [[_COMMUNITY_Vehicle Interface Rationale A|Vehicle Interface Rationale A]]
- [[_COMMUNITY_Vehicle Interface Rationale B|Vehicle Interface Rationale B]]
- [[_COMMUNITY_Vehicle Interface Rationale C|Vehicle Interface Rationale C]]
- [[_COMMUNITY_Vehicle Interface Rationale D|Vehicle Interface Rationale D]]
- [[_COMMUNITY_Vehicle Interface Rationale E|Vehicle Interface Rationale E]]
- [[_COMMUNITY_Core Interfaces Init|Core Interfaces Init]]
- [[_COMMUNITY_Knowledge Graph Init|Knowledge Graph Init]]
- [[_COMMUNITY_Services Init|Services Init]]
- [[_COMMUNITY_ELM327 Rationale A|ELM327 Rationale A]]
- [[_COMMUNITY_ELM327 Rationale B|ELM327 Rationale B]]
- [[_COMMUNITY_Connector Module Init|Connector Module Init]]
- [[_COMMUNITY_Chunker Rationale|Chunker Rationale]]
- [[_COMMUNITY_Embedder Rationale A|Embedder Rationale A]]
- [[_COMMUNITY_Embedder Rationale B|Embedder Rationale B]]
- [[_COMMUNITY_Tests Init|Tests Init]]
- [[_COMMUNITY_E2E Tests Init|E2E Tests Init]]
- [[_COMMUNITY_Integration Tests Init|Integration Tests Init]]
- [[_COMMUNITY_Unit Tests Init|Unit Tests Init]]
- [[_COMMUNITY_Next.js Type Declarations|Next.js Type Declarations]]
- [[_COMMUNITY_Next.js Config|Next.js Config]]
- [[_COMMUNITY_PostCSS Config|PostCSS Config]]
- [[_COMMUNITY_Tailwind Config|Tailwind Config]]
- [[_COMMUNITY_Sensor Dashboard Component|Sensor Dashboard Component]]
- [[_COMMUNITY_Part Tooltip Component|Part Tooltip Component]]
- [[_COMMUNITY_Scene Store|Scene Store]]

## God Nodes (most connected - your core abstractions)
1. `LLMResponse` - 120 edges
2. `RagRetriever` - 90 edges
3. `DiagnosticAgent` - 84 edges
4. `DiagnosticState` - 82 edges
5. `KnowledgeAgent` - 74 edges
6. `DtcResolver` - 67 edges
7. `AgentInterface` - 65 edges
8. `TroubleshootAgent` - 60 edges
9. `execute()` - 58 edges
10. `EventBus` - 49 edges

## Surprising Connections (you probably didn't know these)
- `_llm_returning_text()` --calls--> `LLMResponse`  [INFERRED]
  backend\tests\unit\test_diagnostic_agent.py → backend\adapters\llm_router.py
- `TestThresholdMethod` --uses--> `SensorAgent`  [INFERRED]
  backend\tests\unit\test_sensor_agent.py → backend\agents\sensor_agent.py
- `TestZScoreMethod` --uses--> `SensorAgent`  [INFERRED]
  backend\tests\unit\test_sensor_agent.py → backend\agents\sensor_agent.py
- `TestIsolationForestMethod` --uses--> `SensorAgent`  [INFERRED]
  backend\tests\unit\test_sensor_agent.py → backend\agents\sensor_agent.py
- `TestRouting` --uses--> `SensorAgent`  [INFERRED]
  backend\tests\unit\test_sensor_agent.py → backend\agents\sensor_agent.py

## Hyperedges (group relationships)
- **Engine System Parts Cluster** — blender_enginemain, blender_crankshaft, blender_cylinder_head, blender_engine_block, blender_piston_1, blender_piston_2, blender_piston_3, blender_piston_4, blender_spark_plug_1, blender_spark_plug_2, blender_spark_plug_3, blender_spark_plug_4, blender_camshaft_pulley_1, blender_camshaft_pulley_2, blender_fly_wheel, blender_ring_gear, blender_oil_pan [EXTRACTED 1.00]
- **Exhaust System Parts Cluster** — blender_exhaustexport, blender_exhaust_manifold, blender_catalytic_converter_l, blender_catalytic_converter_r, blender_muffler_1, blender_muffler_2, blender_o2_sensor, blender_tailpipe_l, blender_tailpipe_r [EXTRACTED 1.00]
- **Coolant System Parts Cluster** — blender_coolantsystemexport, blender_radiator, blender_water_pump, blender_thermostat, blender_fan, blender_heater_core, blender_coolant_expansion_tank [EXTRACTED 1.00]
- **Brake System Parts Cluster** — blender_brakeexport, blender_master_cylinder, blender_brake_fluid_reservoir, blender_caliper_disc_l, blender_caliper_disc_r, blender_disk_l, blender_disk_r, blender_drum_brake_l, blender_drum_brake_r, blender_brake_pedal, blender_parking_brake_handle [EXTRACTED 1.00]
- **Fuel System Parts Cluster** — blender_fuelsystemexport, blender_fuel_tank, blender_fuel_pump, blender_fuel_filter, blender_fuel_injector_assembly, blender_intake_manifold, blender_throttle_body, blender_tps, blender_air_cleaner, blender_air_filter, blender_evap_canister [EXTRACTED 1.00]
- **Car Body Parts Cluster** — blender_carbody, blender_body, blender_bonnet, blender_wheel_front_left, blender_wheel_front_right, blender_wheel_rear_left, blender_wheel_rear_right [EXTRACTED 1.00]
- **Three-Graph Knowledge System** — claudemd_semantic_graph, claudemd_episodic_graph, claudemd_procedural_graph, claudemd_apache_age [EXTRACTED 1.00]
- **LangGraph Multi-Agent System** — claudemd_langgraph, claudemd_supervisor_agent, claudemd_diagnostic_agent, claudemd_troubleshoot_agent, claudemd_sensor_agent, claudemd_knowledge_agent, claudemd_diagnostic_state [EXTRACTED 1.00]
- **Multimodal RAG Pipeline** — claudemd_bge_m3, claudemd_colqwen25, claudemd_qdrant, claudemd_ingestion_pipeline, claudemd_knowledge_agent [EXTRACTED 1.00]
- **AutoDiag Full Stack** — claudemd_fastapi_backend, claudemd_tauri2_frontend, claudemd_nextjs16, claudemd_react_three_fiber, claudemd_ws_bridge, claudemd_langgraph [EXTRACTED 1.00]

## Communities

### Community 0 - "RAG Ingestion Pipeline"
Cohesion: 0.03
Nodes (88): _detect_heading(), HeaderAwareChunker, Header-aware recursive text splitter for PDF manual ingestion.  Produces two tie, Internal: a run of non-heading text sharing a section context., Convert pages to a flat list of _Segments, updating section_path on headings., Greedily pack segments into chunks, rolling back by overlap on overflow., Split a single oversized segment at word boundaries with overlap., Derive child chunks from a parent TextChunk. (+80 more)

### Community 1 - "Agent Framework & LangGraph Engine"
Cohesion: 0.04
Nodes (121): AgentInterface, Contract every AutoDiag agent must honor.      Attributes:         name: Stable, Run one agent step and return the updated state.          Implementations MUST:, AgentInterface, GraphRecursionError, WebSocket JSON-RPC 2.0 bridge between the client and the backend.  Implements th, Return (anomaly_pid_list, critical_alert_strings).      anomaly_pid_list — PIDs, Push ``update_sensors`` notifications every ``interval`` seconds.      Runs as a (+113 more)

### Community 2 - "Diagnostic Agent & DTC Analysis"
Cohesion: 0.03
Nodes (100): _clip01(), DiagnosticAgent, _extract_json_object(), _format_anomaly_block(), _format_dtc_block(), _format_kg_block(), _format_manual_context_block(), _format_selected_part() (+92 more)

### Community 3 - "MCP Servers & Repair Tools"
Cohesion: 0.03
Nodes (87): build_mcp_tool_registry(), list_mcp_servers(), PDF-to-Qdrant ingestion pipeline for AutoDiag vehicle manuals.  Public surface::, Return metadata for all registered MCP servers.      Useful for health checks, s, Build the tool registry populated with MCP-server-backed callables.      Returns, get_torque_specs(), init_retriever(), main() (+79 more)

### Community 4 - "LLM Router & Cloud Adapters"
Cohesion: 0.05
Nodes (72): GeminiAdapter, Google Gemini adapter — thin wrapper around LiteLLM.  Uses the Google AI Studio, LiteLLM-backed adapter for Google Gemini., Clamp temperature to >= 1.0 for Gemini 3 models.          LiteLLM warns that tem, _fallback_error(), from_env(), get_router(), LLMResponse (+64 more)

### Community 5 - "Sensor Agent & WebSocket Bridge"
Cohesion: 0.05
Nodes (88): BaseModel, _build_ai_response(), _check_stream_thresholds(), _diagnostic_state(), dispatch(), _drain_pending_commands(), _dtc_to_sequence_id(), _error() (+80 more)

### Community 6 - "OBD-II ELM327 Connector"
Cohesion: 0.04
Nodes (76): _decode_dtc(), ELM327Client, ELM327Error, _hex_bytes(), Custom ELM327 wrapper using only pyserial (BSD-3).  Implements the minimum subse, Send a single AT or OBD command and read until the prompt.          Args:, Parse a Mode 03 / Mode 07 DTC response.          Args:             reply: Raw EL, Read the 17-character VIN via Mode 09 PID 02.          Returns:             The (+68 more)

### Community 7 - "Supervisor & Multi-Agent Routing"
Cohesion: 0.07
Nodes (71): execute(), RuntimeError, empty_state(), Build a fresh DiagnosticState with required fields populated.      Args:, _last_user_message(), _normalize_to_state(), _parse_intent(), _rule_based_intent() (+63 more)

### Community 8 - "Blender 3D Vehicle Parts"
Cohesion: 0.03
Nodes (73): Air Cleaner, Air Filter, Car Body Shell, Bonnet (Hood), Brake Fluid Reservoir, Brake Pedal, BrakeExport Assembly, Caliper Disc L (+65 more)

### Community 9 - "Core Interfaces & ABCs"
Cohesion: 0.04
Nodes (43): ABC, Abstract base class for every LangGraph agent in AutoDiag.  Every concrete agent, log_repair(), main(), _parse_args(), FastMCP server for repair case history search and outcome logging.  Tools: - ``s, CLI entrypoint — run the FastMCP history server.      Args:         argv: Argume, Search past DecisionTrace records matching a DTC code and vehicle class.      Qu (+35 more)

### Community 10 - "Platform Architecture Docs"
Cohesion: 0.05
Nodes (47): ACE Self-Learning Loop, Apache AGE (PostgreSQL Graph), AutoDiag Platform, Bayesian Update Formula (P_new = α × obs + (1-α) × P_old), Bayesian Edge Updater, BGE-M3 Embeddings, BRIDGE_CONTRACT.md, CAN Bus Safety (Read-Only Default) (+39 more)

### Community 11 - "DiagnosticState TypedDict"
Cohesion: 0.1
Nodes (22): AnomalyFlag, AuditEntry, Diagnosis, DTC, FeedbackEntry, DiagnosticState — the single source of truth passed between LangGraph nodes.  Ev, A diagnostic trouble code as decoded from OBD-II Mode 03 / 07 / 0A., A single sample from an OBD-II PID or CAN signal. (+14 more)

### Community 12 - "Vehicle Service & Profiles"
Cohesion: 0.08
Nodes (34): TestProfileLoading, Unit tests for the VIN-based vehicle resolution service., test_decode_vin_year_2010(), test_decode_vin_year_2020(), test_decode_vin_year_2024(), test_decode_vin_year_2030_last_letter(), test_decode_vin_year_digits_2031_2039(), test_decode_vin_year_lowercase_accepted() (+26 more)

### Community 13 - "Plugin Registry & DI"
Cohesion: 0.1
Nodes (15): Plugin registry with importlib-driven discovery.  Modules under a configured pac, Return all registered plugin names, sorted., Dynamic plugin registry keyed by ``cls.name``.      Args:         base_class: Th, Walk ``self.package`` and register every concrete subclass.          Returns:, Manually register a plugin. Useful in tests and for decorators., Registry, _Alpha, _Base (+7 more)

### Community 14 - "Manuals MCP Server Tests"
Cohesion: 0.1
Nodes (32): _call(), Integration tests for the manuals FastMCP server.  Tests run in-process against, Initialize the manuals MCP server with the test corpus and clean up., Invoke a FastMCP tool and unwrap the result to a native Python value.      Handl, All four manuals tools must appear in the FastMCP tool list., Component name match must be case-insensitive substring., Calling _require_retriever() after init_retriever() returns the same instance., server() (+24 more)

### Community 15 - "Bridge WebSocket Tests"
Cohesion: 0.1
Nodes (10): Register ``handler`` for ``subject``., Return the number of handlers registered for ``subject``., Integration tests for the WebSocket JSON-RPC bridge., _recv_response(), test_handler_exceptions_are_isolated(), test_publish_reaches_subscribers(), TestEventBusFanout, TestHealth (+2 more)

### Community 16 - "Frontend Chat & Bridge Provider"
Cohesion: 0.12
Nodes (8): BridgeProvider(), vote(), respond(), handleSubmit(), normalizeDtc(), normalizeDtcList(), sendBridge(), useBridge()

### Community 17 - "Blender Asset Pipeline Scripts"
Cohesion: 0.19
Nodes (12): assign_metadata(), _candidate_paths(), Bulk-assign AutoDiag custom properties to Blender objects.  Usage in Blender:, _resolve_metadata_path(), _serialize_value(), Load ColQwen2.5 model weights.  Call once at startup.          Raises:, build_scene(), _hex_to_rgba() (+4 more)

### Community 18 - "OBD Server Integration Tests"
Cohesion: 0.24
Nodes (12): _call(), Integration tests for the OBD-II FastMCP server, end-to-end via simulator.  Thes, Invoke a FastMCP tool and unwrap the result into native Python.      FastMCP ret, test_audit_trail_records_every_command(), test_audit_trail_records_freeze_frame_subcommands(), test_get_protocol_info_returns_voltage_and_protocol(), test_read_dtcs_merges_stored_and_pending(), test_read_freeze_frame_returns_snapshot() (+4 more)

### Community 19 - "Workflow Panel UI"
Cohesion: 0.33
Nodes (0): 

### Community 20 - "3D Scene & Command Consumer"
Cohesion: 0.33
Nodes (2): use3DCommands(), CommandConsumer()

### Community 21 - "Part Highlighter Component"
Cohesion: 0.4
Nodes (0): 

### Community 22 - "Vehicle Model & Part Registry"
Cohesion: 0.5
Nodes (0): 

### Community 23 - "App Entry & Home Page"
Cohesion: 0.67
Nodes (0): 

### Community 24 - "DTC Panel Component"
Cohesion: 0.67
Nodes (0): 

### Community 25 - "Gauge Sensor Component"
Cohesion: 0.67
Nodes (0): 

### Community 26 - "X-Ray Controller"
Cohesion: 0.67
Nodes (0): 

### Community 27 - "X-Ray Material Shader"
Cohesion: 0.67
Nodes (0): 

### Community 28 - "Root Layout"
Cohesion: 1.0
Nodes (0): 

### Community 29 - "Chat Panel"
Cohesion: 1.0
Nodes (0): 

### Community 30 - "Camera Controller"
Cohesion: 1.0
Nodes (0): 

### Community 31 - "Exploded View Component"
Cohesion: 1.0
Nodes (0): 

### Community 32 - "X-Ray Toggle"
Cohesion: 1.0
Nodes (0): 

### Community 33 - "Session Store"
Cohesion: 1.0
Nodes (0): 

### Community 34 - "Telemetry Store"
Cohesion: 1.0
Nodes (0): 

### Community 35 - "Vehicle Manifest & Profile Config"
Cohesion: 1.0
Nodes (2): VIN Manifest (manifest.json), Vehicle Profile YAML

### Community 36 - "Backend Init"
Cohesion: 1.0
Nodes (0): 

### Community 37 - "Adapter Module Init"
Cohesion: 1.0
Nodes (0): 

### Community 38 - "Agents Module Init"
Cohesion: 1.0
Nodes (0): 

### Community 39 - "Agent Skills Init"
Cohesion: 1.0
Nodes (0): 

### Community 40 - "Core Module Init"
Cohesion: 1.0
Nodes (0): 

### Community 41 - "Memory Interface Rationale A"
Cohesion: 1.0
Nodes (1): Persist a value under ``key``.          Args:             key: Stable identifier

### Community 42 - "Memory Interface Rationale B"
Cohesion: 1.0
Nodes (1): Fetch the value for ``key`` or ``None`` if it does not exist.          Args:

### Community 43 - "Memory Interface Rationale C"
Cohesion: 1.0
Nodes (1): Semantic search returning the top-k most relevant items.          Args:

### Community 44 - "Tool Interface Rationale"
Cohesion: 1.0
Nodes (1): Execute the tool with validated parameters.          Implementations MUST:

### Community 45 - "Vehicle Interface Rationale A"
Cohesion: 1.0
Nodes (1): Open the adapter on ``port`` and run the init handshake.          Args:

### Community 46 - "Vehicle Interface Rationale B"
Cohesion: 1.0
Nodes (1): Read the 17-character Vehicle Identification Number via Mode 09.          Return

### Community 47 - "Vehicle Interface Rationale C"
Cohesion: 1.0
Nodes (1): Read stored diagnostic trouble codes via Mode 03.          Returns:

### Community 48 - "Vehicle Interface Rationale D"
Cohesion: 1.0
Nodes (1): Read a single live parameter via Mode 01.          Args:             pid: Two-ch

### Community 49 - "Vehicle Interface Rationale E"
Cohesion: 1.0
Nodes (1): Close the adapter cleanly. Idempotent.

### Community 50 - "Core Interfaces Init"
Cohesion: 1.0
Nodes (0): 

### Community 51 - "Knowledge Graph Init"
Cohesion: 1.0
Nodes (0): 

### Community 52 - "Services Init"
Cohesion: 1.0
Nodes (0): 

### Community 53 - "ELM327 Rationale A"
Cohesion: 1.0
Nodes (1): Concatenate every hex byte across all lines of an ELM327 reply.          Tolerat

### Community 54 - "ELM327 Rationale B"
Cohesion: 1.0
Nodes (1): Decode a 2-byte DTC pair into a P/C/B/U code string.          First nibble of ``

### Community 55 - "Connector Module Init"
Cohesion: 1.0
Nodes (0): 

### Community 56 - "Chunker Rationale"
Cohesion: 1.0
Nodes (1): Return the cleaned heading text if *line* is a section header, else None.

### Community 57 - "Embedder Rationale A"
Cohesion: 1.0
Nodes (1): True if the real model weights are in memory.

### Community 58 - "Embedder Rationale B"
Cohesion: 1.0
Nodes (1): True if the real model weights are in memory.

### Community 59 - "Tests Init"
Cohesion: 1.0
Nodes (0): 

### Community 60 - "E2E Tests Init"
Cohesion: 1.0
Nodes (0): 

### Community 61 - "Integration Tests Init"
Cohesion: 1.0
Nodes (0): 

### Community 62 - "Unit Tests Init"
Cohesion: 1.0
Nodes (0): 

### Community 63 - "Next.js Type Declarations"
Cohesion: 1.0
Nodes (0): 

### Community 64 - "Next.js Config"
Cohesion: 1.0
Nodes (0): 

### Community 65 - "PostCSS Config"
Cohesion: 1.0
Nodes (0): 

### Community 66 - "Tailwind Config"
Cohesion: 1.0
Nodes (0): 

### Community 67 - "Sensor Dashboard Component"
Cohesion: 1.0
Nodes (0): 

### Community 68 - "Part Tooltip Component"
Cohesion: 1.0
Nodes (0): 

### Community 69 - "Scene Store"
Cohesion: 1.0
Nodes (0): 

## Knowledge Gaps
- **186 isolated node(s):** `AutoDiag FastAPI entrypoint.  Exposes:     - GET  /health        liveness probe`, `Startup / shutdown hooks.`, `Liveness probe. Returns ``{"status": "ok"}``.`, `WebSocket bridge — delegates to the JSON-RPC handler.`, `Inject a named fault into the ELM327 simulator.      Available fault names:` (+181 more)
  These have ≤1 connection - possible missing edges or undocumented components.
- **Thin community `Root Layout`** (2 nodes): `layout.tsx`, `RootLayout()`
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.
- **Thin community `Chat Panel`** (2 nodes): `handleKey()`, `ChatPanel.tsx`
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.
- **Thin community `Camera Controller`** (2 nodes): `CameraController()`, `CameraController.tsx`
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.
- **Thin community `Exploded View Component`** (2 nodes): `ExplodedView.tsx`, `ExplodedView()`
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.
- **Thin community `X-Ray Toggle`** (2 nodes): `XRayToggle.tsx`, `XRayToggle()`
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.
- **Thin community `Session Store`** (2 nodes): `sessionStore.ts`, `newSessionId()`
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.
- **Thin community `Telemetry Store`** (2 nodes): `telemetryStore.ts`, `appendCapped()`
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.
- **Thin community `Vehicle Manifest & Profile Config`** (2 nodes): `VIN Manifest (manifest.json)`, `Vehicle Profile YAML`
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.
- **Thin community `Backend Init`** (1 nodes): `__init__.py`
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.
- **Thin community `Adapter Module Init`** (1 nodes): `__init__.py`
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.
- **Thin community `Agents Module Init`** (1 nodes): `__init__.py`
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.
- **Thin community `Agent Skills Init`** (1 nodes): `__init__.py`
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.
- **Thin community `Core Module Init`** (1 nodes): `__init__.py`
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.
- **Thin community `Memory Interface Rationale A`** (1 nodes): `Persist a value under ``key``.          Args:             key: Stable identifier`
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.
- **Thin community `Memory Interface Rationale B`** (1 nodes): `Fetch the value for ``key`` or ``None`` if it does not exist.          Args:`
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.
- **Thin community `Memory Interface Rationale C`** (1 nodes): `Semantic search returning the top-k most relevant items.          Args:`
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.
- **Thin community `Tool Interface Rationale`** (1 nodes): `Execute the tool with validated parameters.          Implementations MUST:`
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.
- **Thin community `Vehicle Interface Rationale A`** (1 nodes): `Open the adapter on ``port`` and run the init handshake.          Args:`
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.
- **Thin community `Vehicle Interface Rationale B`** (1 nodes): `Read the 17-character Vehicle Identification Number via Mode 09.          Return`
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.
- **Thin community `Vehicle Interface Rationale C`** (1 nodes): `Read stored diagnostic trouble codes via Mode 03.          Returns:`
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.
- **Thin community `Vehicle Interface Rationale D`** (1 nodes): `Read a single live parameter via Mode 01.          Args:             pid: Two-ch`
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.
- **Thin community `Vehicle Interface Rationale E`** (1 nodes): `Close the adapter cleanly. Idempotent.`
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.
- **Thin community `Core Interfaces Init`** (1 nodes): `__init__.py`
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.
- **Thin community `Knowledge Graph Init`** (1 nodes): `__init__.py`
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.
- **Thin community `Services Init`** (1 nodes): `__init__.py`
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.
- **Thin community `ELM327 Rationale A`** (1 nodes): `Concatenate every hex byte across all lines of an ELM327 reply.          Tolerat`
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.
- **Thin community `ELM327 Rationale B`** (1 nodes): `Decode a 2-byte DTC pair into a P/C/B/U code string.          First nibble of ```
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.
- **Thin community `Connector Module Init`** (1 nodes): `__init__.py`
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.
- **Thin community `Chunker Rationale`** (1 nodes): `Return the cleaned heading text if *line* is a section header, else None.`
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.
- **Thin community `Embedder Rationale A`** (1 nodes): `True if the real model weights are in memory.`
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.
- **Thin community `Embedder Rationale B`** (1 nodes): `True if the real model weights are in memory.`
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.
- **Thin community `Tests Init`** (1 nodes): `__init__.py`
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.
- **Thin community `E2E Tests Init`** (1 nodes): `__init__.py`
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.
- **Thin community `Integration Tests Init`** (1 nodes): `__init__.py`
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.
- **Thin community `Unit Tests Init`** (1 nodes): `__init__.py`
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.
- **Thin community `Next.js Type Declarations`** (1 nodes): `next-env.d.ts`
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.
- **Thin community `Next.js Config`** (1 nodes): `next.config.ts`
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.
- **Thin community `PostCSS Config`** (1 nodes): `postcss.config.mjs`
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.
- **Thin community `Tailwind Config`** (1 nodes): `tailwind.config.ts`
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.
- **Thin community `Sensor Dashboard Component`** (1 nodes): `SensorDashboard.tsx`
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.
- **Thin community `Part Tooltip Component`** (1 nodes): `PartTooltip.tsx`
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.
- **Thin community `Scene Store`** (1 nodes): `sceneStore.ts`
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.

## Suggested Questions
_Questions this graph is uniquely positioned to answer:_

- **Why does `DiagnosticState` connect `Agent Framework & LangGraph Engine` to `Core Interfaces & ABCs`, `Diagnostic Agent & DTC Analysis`, `DiagnosticState TypedDict`, `Supervisor & Multi-Agent Routing`?**
  _High betweenness centrality (0.085) - this node is a cross-community bridge._
- **Why does `LLMResponse` connect `LLM Router & Cloud Adapters` to `Agent Framework & LangGraph Engine`, `Diagnostic Agent & DTC Analysis`, `MCP Servers & Repair Tools`, `Supervisor & Multi-Agent Routing`?**
  _High betweenness centrality (0.072) - this node is a cross-community bridge._
- **Why does `RagRetriever` connect `MCP Servers & Repair Tools` to `Agent Framework & LangGraph Engine`, `Diagnostic Agent & DTC Analysis`, `Supervisor & Multi-Agent Routing`?**
  _High betweenness centrality (0.068) - this node is a cross-community bridge._
- **Are the 116 inferred relationships involving `LLMResponse` (e.g. with `GeminiAdapter` and `Google Gemini adapter — thin wrapper around LiteLLM.  Uses the Google AI Studio`) actually correct?**
  _`LLMResponse` has 116 INFERRED edges - model-reasoned connections that need verification._
- **Are the 73 inferred relationships involving `RagRetriever` (e.g. with `ToolInterface` and `FastMCP server exposing manual search, diagram search, torque specs, and TSB sea`) actually correct?**
  _`RagRetriever` has 73 INFERRED edges - model-reasoned connections that need verification._
- **Are the 66 inferred relationships involving `DiagnosticAgent` (e.g. with `AgentInterface` and `DiagnosticState`) actually correct?**
  _`DiagnosticAgent` has 66 INFERRED edges - model-reasoned connections that need verification._
- **Are the 78 inferred relationships involving `DiagnosticState` (e.g. with `DiagnosticAgent` and `Diagnostic agent — root-cause analysis from DTCs, sensors, and KG patterns.  Pip`) actually correct?**
  _`DiagnosticState` has 78 INFERRED edges - model-reasoned connections that need verification._