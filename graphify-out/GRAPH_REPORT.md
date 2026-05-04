# Graph Report - E:\Technod8\Agentic Vehicle Diagnostic System\avds-platform\.worktrees\ace-phase3-curator  (2026-05-04)

## Corpus Check
- 123 files · ~256,427 words
- Verdict: corpus is large enough that graph structure adds value.

## Summary
- 1980 nodes · 5095 edges · 95 communities detected
- Extraction: 47% EXTRACTED · 53% INFERRED · 0% AMBIGUOUS · INFERRED: 2675 edges (avg confidence: 0.63)
- Token cost: 0 input · 0 output

## Community Hubs (Navigation)
- [[_COMMUNITY_Community 0|Community 0]]
- [[_COMMUNITY_Community 1|Community 1]]
- [[_COMMUNITY_Community 2|Community 2]]
- [[_COMMUNITY_Community 3|Community 3]]
- [[_COMMUNITY_Community 4|Community 4]]
- [[_COMMUNITY_Community 5|Community 5]]
- [[_COMMUNITY_Community 6|Community 6]]
- [[_COMMUNITY_Community 7|Community 7]]
- [[_COMMUNITY_Community 8|Community 8]]
- [[_COMMUNITY_Community 9|Community 9]]
- [[_COMMUNITY_Community 10|Community 10]]
- [[_COMMUNITY_Community 11|Community 11]]
- [[_COMMUNITY_Community 12|Community 12]]
- [[_COMMUNITY_Community 13|Community 13]]
- [[_COMMUNITY_Community 14|Community 14]]
- [[_COMMUNITY_Community 15|Community 15]]
- [[_COMMUNITY_Community 16|Community 16]]
- [[_COMMUNITY_Community 17|Community 17]]
- [[_COMMUNITY_Community 18|Community 18]]
- [[_COMMUNITY_Community 19|Community 19]]
- [[_COMMUNITY_Community 20|Community 20]]
- [[_COMMUNITY_Community 21|Community 21]]
- [[_COMMUNITY_Community 22|Community 22]]
- [[_COMMUNITY_Community 23|Community 23]]
- [[_COMMUNITY_Community 24|Community 24]]
- [[_COMMUNITY_Community 25|Community 25]]
- [[_COMMUNITY_Community 26|Community 26]]
- [[_COMMUNITY_Community 27|Community 27]]
- [[_COMMUNITY_Community 28|Community 28]]
- [[_COMMUNITY_Community 29|Community 29]]
- [[_COMMUNITY_Community 30|Community 30]]
- [[_COMMUNITY_Community 31|Community 31]]
- [[_COMMUNITY_Community 32|Community 32]]
- [[_COMMUNITY_Community 33|Community 33]]
- [[_COMMUNITY_Community 34|Community 34]]
- [[_COMMUNITY_Community 35|Community 35]]
- [[_COMMUNITY_Community 36|Community 36]]
- [[_COMMUNITY_Community 37|Community 37]]
- [[_COMMUNITY_Community 38|Community 38]]
- [[_COMMUNITY_Community 39|Community 39]]
- [[_COMMUNITY_Community 40|Community 40]]
- [[_COMMUNITY_Community 41|Community 41]]
- [[_COMMUNITY_Community 42|Community 42]]
- [[_COMMUNITY_Community 43|Community 43]]
- [[_COMMUNITY_Community 44|Community 44]]
- [[_COMMUNITY_Community 45|Community 45]]
- [[_COMMUNITY_Community 46|Community 46]]
- [[_COMMUNITY_Community 47|Community 47]]
- [[_COMMUNITY_Community 48|Community 48]]
- [[_COMMUNITY_Community 49|Community 49]]
- [[_COMMUNITY_Community 50|Community 50]]
- [[_COMMUNITY_Community 51|Community 51]]
- [[_COMMUNITY_Community 52|Community 52]]
- [[_COMMUNITY_Community 53|Community 53]]
- [[_COMMUNITY_Community 54|Community 54]]
- [[_COMMUNITY_Community 55|Community 55]]
- [[_COMMUNITY_Community 56|Community 56]]
- [[_COMMUNITY_Community 57|Community 57]]
- [[_COMMUNITY_Community 58|Community 58]]
- [[_COMMUNITY_Community 59|Community 59]]
- [[_COMMUNITY_Community 60|Community 60]]
- [[_COMMUNITY_Community 61|Community 61]]
- [[_COMMUNITY_Community 62|Community 62]]
- [[_COMMUNITY_Community 63|Community 63]]
- [[_COMMUNITY_Community 64|Community 64]]
- [[_COMMUNITY_Community 65|Community 65]]
- [[_COMMUNITY_Community 66|Community 66]]
- [[_COMMUNITY_Community 67|Community 67]]
- [[_COMMUNITY_Community 68|Community 68]]
- [[_COMMUNITY_Community 69|Community 69]]
- [[_COMMUNITY_Community 70|Community 70]]
- [[_COMMUNITY_Community 71|Community 71]]
- [[_COMMUNITY_Community 72|Community 72]]
- [[_COMMUNITY_Community 73|Community 73]]
- [[_COMMUNITY_Community 74|Community 74]]
- [[_COMMUNITY_Community 75|Community 75]]
- [[_COMMUNITY_Community 76|Community 76]]
- [[_COMMUNITY_Community 77|Community 77]]
- [[_COMMUNITY_Community 78|Community 78]]
- [[_COMMUNITY_Community 79|Community 79]]
- [[_COMMUNITY_Community 80|Community 80]]
- [[_COMMUNITY_Community 81|Community 81]]
- [[_COMMUNITY_Community 82|Community 82]]
- [[_COMMUNITY_Community 83|Community 83]]
- [[_COMMUNITY_Community 84|Community 84]]
- [[_COMMUNITY_Community 85|Community 85]]
- [[_COMMUNITY_Community 86|Community 86]]
- [[_COMMUNITY_Community 87|Community 87]]
- [[_COMMUNITY_Community 88|Community 88]]
- [[_COMMUNITY_Community 89|Community 89]]
- [[_COMMUNITY_Community 90|Community 90]]
- [[_COMMUNITY_Community 91|Community 91]]
- [[_COMMUNITY_Community 92|Community 92]]
- [[_COMMUNITY_Community 93|Community 93]]
- [[_COMMUNITY_Community 94|Community 94]]

## God Nodes (most connected - your core abstractions)
1. `DiagnosticState` - 171 edges
2. `LLMResponse` - 131 edges
3. `DiagnosticAgent` - 120 edges
4. `TroubleshootAgent` - 108 edges
5. `EventBus` - 99 edges
6. `AgentInterface` - 99 edges
7. `RagRetriever` - 94 edges
8. `AsyncAGEClient` - 91 edges
9. `ELM327Simulator` - 88 edges
10. `KnowledgeAgent` - 82 edges

## Surprising Connections (you probably didn't know these)
- `Google Gemini adapter — thin wrapper around LiteLLM.  Uses the Google AI Studio` --uses--> `LLMResponse`  [INFERRED]
  backend\adapters\gemini_adapter.py → E:\Technod8\Agentic Vehicle Diagnostic System\avds-platform\.worktrees\ace-phase3-curator\backend\adapters\llm_router.py
- `LiteLLM-backed adapter for Google Gemini.` --uses--> `LLMResponse`  [INFERRED]
  backend\adapters\gemini_adapter.py → E:\Technod8\Agentic Vehicle Diagnostic System\avds-platform\.worktrees\ace-phase3-curator\backend\adapters\llm_router.py
- `Clamp temperature to >= 1.0 for Gemini 3 models.          LiteLLM warns that tem` --uses--> `LLMResponse`  [INFERRED]
  backend\adapters\gemini_adapter.py → E:\Technod8\Agentic Vehicle Diagnostic System\avds-platform\.worktrees\ace-phase3-curator\backend\adapters\llm_router.py
- `Clamp temperature to >= 1.0 for Gemini 3 models.          LiteLLM warns that tem` --uses--> `LLMResponse`  [INFERRED]
  E:\Technod8\Agentic Vehicle Diagnostic System\avds-platform\backend\adapters\gemini_adapter.py → E:\Technod8\Agentic Vehicle Diagnostic System\avds-platform\.worktrees\ace-phase3-curator\backend\adapters\llm_router.py
- `LLMResponse` --uses--> `Ollama local LLM adapter — thin wrapper around LiteLLM.  Routes through LiteLLM'`  [INFERRED]
  E:\Technod8\Agentic Vehicle Diagnostic System\avds-platform\.worktrees\ace-phase3-curator\backend\adapters\llm_router.py → backend\adapters\ollama_adapter.py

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

### Community 0 - "Community 0"
Cohesion: 0.02
Nodes (160): AGEClientError, _AgtypeLoader, AsyncAGEClient, _configure_conn(), Async Apache AGE client for AutoDiag knowledge graphs.  Wraps psycopg3 AsyncConn, Close the connection pool gracefully., Execute a parameterised Cypher query and return rows as dicts.          Args:, Execute a Cypher statement that returns no columns (MERGE, SET, etc.). (+152 more)

### Community 1 - "Community 1"
Cohesion: 0.04
Nodes (149): AgentInterface, DiagnosticAgent, Extract the ``diagnoses`` array from the LLM JSON response., Emit a low-confidence stub when the LLM fails or returns nothing., Return (gate_action, next_agent) and emit any bridge commands., _stamp_ids(), DtcResolver, _default_agents() (+141 more)

### Community 2 - "Community 2"
Cohesion: 0.03
Nodes (162): AgentInterface, Abstract base class for every LangGraph agent in AutoDiag.  Every concrete agent, Contract every AutoDiag agent must honor.      Attributes:         name: Stable, Run one agent step and return the updated state.          Implementations MUST:, _get_simulator(), get_simulator_dtc_catalog(), get_simulator_status(), GraphRecursionError (+154 more)

### Community 3 - "Community 3"
Cohesion: 0.03
Nodes (116): _build_ai_response(), _check_stream_thresholds(), _critical_alert_label(), _diagnostic_state(), dispatch(), _drain_pending_commands(), _dtc_to_sequence_id(), _error() (+108 more)

### Community 4 - "Community 4"
Cohesion: 0.03
Nodes (90): Open the connection pool.  Must be called before any other method., _detect_heading(), HeaderAwareChunker, Header-aware recursive text splitter for PDF manual ingestion.  Produces two tie, Internal: a run of non-heading text sharing a section context., Convert pages to a flat list of _Segments, updating section_path on headings., Greedily pack segments into chunks, rolling back by overlap on overflow., Split a single oversized segment at word boundaries with overlap. (+82 more)

### Community 5 - "Community 5"
Cohesion: 0.02
Nodes (75): ABC, assign_metadata(), _candidate_paths(), Bulk-assign AutoDiag custom properties to Blender objects.  Usage in Blender:, _resolve_metadata_path(), _serialize_value(), Resolve OBD-II / UDS DTC codes to candidate parts via per-vehicle JSON., Load ColQwen2.5 model weights.  Call once at startup.          Raises: (+67 more)

### Community 6 - "Community 6"
Cohesion: 0.04
Nodes (81): GeminiAdapter, Google Gemini adapter — thin wrapper around LiteLLM.  Uses the Google AI Studio, Clamp temperature to >= 1.0 for Gemini 3 models.          LiteLLM warns that tem, LiteLLM-backed adapter for Google Gemini., Clamp temperature to >= 1.0 for Gemini 3 models.          LiteLLM warns that tem, _fallback_error(), from_env(), get_router() (+73 more)

### Community 7 - "Community 7"
Cohesion: 0.03
Nodes (85): _decode_dtc(), ELM327Client, ELM327Error, _hex_bytes(), Custom ELM327 wrapper using only pyserial (BSD-3).  Implements the minimum subse, Send a single AT or OBD command and read until the prompt.          Args:, Parse a Mode 03 / Mode 07 DTC response.          Args:             reply: Raw EL, Read the 17-character VIN via Mode 09 PID 02.          Returns:             The (+77 more)

### Community 8 - "Community 8"
Cohesion: 0.06
Nodes (83): execute(), route_from_state(), RuntimeError, empty_state(), Build a fresh DiagnosticState with required fields populated.      Args:, _llm_returning_json(), _llm_returning_text(), resolver() (+75 more)

### Community 9 - "Community 9"
Cohesion: 0.03
Nodes (73): Air Cleaner, Air Filter, Car Body Shell, Bonnet (Hood), Brake Fluid Reservoir, Brake Pedal, BrakeExport Assembly, Caliper Disc L (+65 more)

### Community 10 - "Community 10"
Cohesion: 0.04
Nodes (52): _default_assets_root(), _hit(), _merge_siblings(), _miss(), DTC → part_uid resolver tool.  Loads each vehicle's ``dtc_mesh_map.json`` lazily, ToolInterface entry point. Validates params and dispatches., Union part lists and pick the most severe label among siblings., Walk up the source tree to ``client/public/assets/vehicles``. (+44 more)

### Community 11 - "Community 11"
Cohesion: 0.12
Nodes (43): handle_message(), _result(), set_age_client(), set_dtc_reader(), set_engine(), set_pid_reader(), set_vin_reader(), _assert_agent_set() (+35 more)

### Community 12 - "Community 12"
Cohesion: 0.05
Nodes (47): ACE Self-Learning Loop, Apache AGE (PostgreSQL Graph), AutoDiag Platform, Bayesian Update Formula (P_new = α × obs + (1-α) × P_old), Bayesian Edge Updater, BGE-M3 Embeddings, BRIDGE_CONTRACT.md, CAN Bus Safety (Read-Only Default) (+39 more)

### Community 13 - "Community 13"
Cohesion: 0.09
Nodes (24): AnomalyFlag, AuditEntry, Diagnosis, DTC, FeedbackEntry, DiagnosticState — the single source of truth passed between LangGraph nodes.  Ev, One row of the per-session audit log., A diagnostic trouble code as decoded from OBD-II Mode 03 / 07 / 0A. (+16 more)

### Community 14 - "Community 14"
Cohesion: 0.07
Nodes (33): _build_citations(), _build_references(), _classify_query_type(), _deterministic_answer_from_references(), _format_past_cases(), _format_references_block(), _format_telemetry_context(), _latest_user_question() (+25 more)

### Community 15 - "Community 15"
Cohesion: 0.08
Nodes (34): TestProfileLoading, Unit tests for the VIN-based vehicle resolution service., test_decode_vin_year_2010(), test_decode_vin_year_2020(), test_decode_vin_year_2024(), test_decode_vin_year_2030_last_letter(), test_decode_vin_year_digits_2031_2039(), test_decode_vin_year_lowercase_accepted() (+26 more)

### Community 16 - "Community 16"
Cohesion: 0.1
Nodes (32): _call(), Integration tests for the manuals FastMCP server.  Tests run in-process against, Initialize the manuals MCP server with the test corpus and clean up., Invoke a FastMCP tool and unwrap the result to a native Python value.      Handl, All four manuals tools must appear in the FastMCP tool list., Component name match must be case-insensitive substring., Calling _require_retriever() after init_retriever() returns the same instance., server() (+24 more)

### Community 17 - "Community 17"
Cohesion: 0.07
Nodes (17): voteDown(), voteUp(), respond(), handleSubmit(), deriveSeverity(), handleMoreInfo(), handleRescan(), handleStartRepair() (+9 more)

### Community 18 - "Community 18"
Cohesion: 0.19
Nodes (21): create_trace(), Append an Outcome node to an existing DecisionTrace.      The episodic graph i, Persist a new DecisionTrace node from a diagnosis dict.      Args:         ag, update_outcome(), _make_client(), Unit tests for decision_trace.create_trace and update_outcome.  All AGE I/O is m, test_creates_node_and_links_dtcs(), test_executes_single_cypher_call() (+13 more)

### Community 19 - "Community 19"
Cohesion: 0.24
Nodes (12): _call(), Integration tests for the OBD-II FastMCP server, end-to-end via simulator.  Thes, Invoke a FastMCP tool and unwrap the result into native Python.      FastMCP ret, test_audit_trail_records_every_command(), test_audit_trail_records_freeze_frame_subcommands(), test_get_protocol_info_returns_voltage_and_protocol(), test_read_dtcs_merges_stored_and_pending(), test_read_freeze_frame_returns_snapshot() (+4 more)

### Community 20 - "Community 20"
Cohesion: 0.32
Nodes (11): build_document(), _collect_dtc_primaries(), main(), _part_meta(), Minimal access path + target motion for RepairPlanner coverage., _spark_plug_sequence(), _step(), _stub_sequence() (+3 more)

### Community 21 - "Community 21"
Cohesion: 0.29
Nodes (1): TestWebSocketErrors

### Community 22 - "Community 22"
Cohesion: 0.33
Nodes (2): use3DCommands(), CommandConsumer()

### Community 23 - "Community 23"
Cohesion: 0.4
Nodes (0): 

### Community 24 - "Community 24"
Cohesion: 0.4
Nodes (0): 

### Community 25 - "Community 25"
Cohesion: 0.5
Nodes (0): 

### Community 26 - "Community 26"
Cohesion: 0.67
Nodes (0): 

### Community 27 - "Community 27"
Cohesion: 0.67
Nodes (0): 

### Community 28 - "Community 28"
Cohesion: 0.67
Nodes (0): 

### Community 29 - "Community 29"
Cohesion: 0.67
Nodes (0): 

### Community 30 - "Community 30"
Cohesion: 0.67
Nodes (0): 

### Community 31 - "Community 31"
Cohesion: 1.0
Nodes (0): 

### Community 32 - "Community 32"
Cohesion: 1.0
Nodes (0): 

### Community 33 - "Community 33"
Cohesion: 1.0
Nodes (0): 

### Community 34 - "Community 34"
Cohesion: 1.0
Nodes (0): 

### Community 35 - "Community 35"
Cohesion: 1.0
Nodes (0): 

### Community 36 - "Community 36"
Cohesion: 1.0
Nodes (0): 

### Community 37 - "Community 37"
Cohesion: 1.0
Nodes (0): 

### Community 38 - "Community 38"
Cohesion: 1.0
Nodes (2): VIN Manifest (manifest.json), Vehicle Profile YAML

### Community 39 - "Community 39"
Cohesion: 1.0
Nodes (0): 

### Community 40 - "Community 40"
Cohesion: 1.0
Nodes (0): 

### Community 41 - "Community 41"
Cohesion: 1.0
Nodes (0): 

### Community 42 - "Community 42"
Cohesion: 1.0
Nodes (0): 

### Community 43 - "Community 43"
Cohesion: 1.0
Nodes (0): 

### Community 44 - "Community 44"
Cohesion: 1.0
Nodes (1): Persist a value under ``key``.          Args:             key: Stable identifier

### Community 45 - "Community 45"
Cohesion: 1.0
Nodes (1): Fetch the value for ``key`` or ``None`` if it does not exist.          Args:

### Community 46 - "Community 46"
Cohesion: 1.0
Nodes (1): Semantic search returning the top-k most relevant items.          Args:

### Community 47 - "Community 47"
Cohesion: 1.0
Nodes (1): Execute the tool with validated parameters.          Implementations MUST:

### Community 48 - "Community 48"
Cohesion: 1.0
Nodes (1): Open the adapter on ``port`` and run the init handshake.          Args:

### Community 49 - "Community 49"
Cohesion: 1.0
Nodes (1): Read the 17-character Vehicle Identification Number via Mode 09.          Return

### Community 50 - "Community 50"
Cohesion: 1.0
Nodes (1): Read stored diagnostic trouble codes via Mode 03.          Returns:

### Community 51 - "Community 51"
Cohesion: 1.0
Nodes (1): Read a single live parameter via Mode 01.          Args:             pid: Two-ch

### Community 52 - "Community 52"
Cohesion: 1.0
Nodes (1): Close the adapter cleanly. Idempotent.

### Community 53 - "Community 53"
Cohesion: 1.0
Nodes (0): 

### Community 54 - "Community 54"
Cohesion: 1.0
Nodes (0): 

### Community 55 - "Community 55"
Cohesion: 1.0
Nodes (0): 

### Community 56 - "Community 56"
Cohesion: 1.0
Nodes (0): 

### Community 57 - "Community 57"
Cohesion: 1.0
Nodes (1): Concatenate every hex byte across all lines of an ELM327 reply.          Tolerat

### Community 58 - "Community 58"
Cohesion: 1.0
Nodes (1): Decode a 2-byte DTC pair into a P/C/B/U code string.          First nibble of ``

### Community 59 - "Community 59"
Cohesion: 1.0
Nodes (0): 

### Community 60 - "Community 60"
Cohesion: 1.0
Nodes (1): Return the cleaned heading text if *line* is a section header, else None.

### Community 61 - "Community 61"
Cohesion: 1.0
Nodes (1): True if the real model weights are in memory.

### Community 62 - "Community 62"
Cohesion: 1.0
Nodes (1): True if the real model weights are in memory.

### Community 63 - "Community 63"
Cohesion: 1.0
Nodes (0): 

### Community 64 - "Community 64"
Cohesion: 1.0
Nodes (0): 

### Community 65 - "Community 65"
Cohesion: 1.0
Nodes (0): 

### Community 66 - "Community 66"
Cohesion: 1.0
Nodes (0): 

### Community 67 - "Community 67"
Cohesion: 1.0
Nodes (0): 

### Community 68 - "Community 68"
Cohesion: 1.0
Nodes (0): 

### Community 69 - "Community 69"
Cohesion: 1.0
Nodes (0): 

### Community 70 - "Community 70"
Cohesion: 1.0
Nodes (0): 

### Community 71 - "Community 71"
Cohesion: 1.0
Nodes (0): 

### Community 72 - "Community 72"
Cohesion: 1.0
Nodes (1): A diagnostic trouble code as decoded from OBD-II Mode 03 / 07 / 0A.

### Community 73 - "Community 73"
Cohesion: 1.0
Nodes (1): A single sample from an OBD-II PID or CAN signal.

### Community 74 - "Community 74"
Cohesion: 1.0
Nodes (1): A statistical anomaly detected by the sensor agent.

### Community 75 - "Community 75"
Cohesion: 1.0
Nodes (1): A candidate root-cause hypothesis with confidence and evidence.

### Community 76 - "Community 76"
Cohesion: 1.0
Nodes (1): One step in a repair / troubleshooting procedure.

### Community 77 - "Community 77"
Cohesion: 1.0
Nodes (1): Technician feedback on a diagnosis.

### Community 78 - "Community 78"
Cohesion: 1.0
Nodes (1): One row of the per-session audit log.

### Community 79 - "Community 79"
Cohesion: 1.0
Nodes (1): The full state object threaded through every LangGraph node.      Marked ``total

### Community 80 - "Community 80"
Cohesion: 1.0
Nodes (1): Build a fresh DiagnosticState with required fields populated.      Args:

### Community 81 - "Community 81"
Cohesion: 1.0
Nodes (1): Liveness probe. Returns ``{"status": "ok"}``.

### Community 82 - "Community 82"
Cohesion: 1.0
Nodes (1): WebSocket bridge — delegates to the JSON-RPC handler.

### Community 83 - "Community 83"
Cohesion: 1.0
Nodes (1): Inject a named fault into the ELM327 simulator.      Available fault names:

### Community 84 - "Community 84"
Cohesion: 1.0
Nodes (1): Return the current simulator state (active fault, etc.).

### Community 85 - "Community 85"
Cohesion: 1.0
Nodes (1): Return bridge wiring status for local debugging.

### Community 86 - "Community 86"
Cohesion: 1.0
Nodes (1): A diagnostic trouble code as decoded from OBD-II Mode 03 / 07 / 0A.

### Community 87 - "Community 87"
Cohesion: 1.0
Nodes (1): A single sample from an OBD-II PID or CAN signal.

### Community 88 - "Community 88"
Cohesion: 1.0
Nodes (1): A statistical anomaly detected by the sensor agent.

### Community 89 - "Community 89"
Cohesion: 1.0
Nodes (1): A candidate root-cause hypothesis with confidence and evidence.

### Community 90 - "Community 90"
Cohesion: 1.0
Nodes (1): One step in a repair / troubleshooting procedure.

### Community 91 - "Community 91"
Cohesion: 1.0
Nodes (1): Technician feedback on a diagnosis.

### Community 92 - "Community 92"
Cohesion: 1.0
Nodes (1): One row of the per-session audit log.

### Community 93 - "Community 93"
Cohesion: 1.0
Nodes (1): The full state object threaded through every LangGraph node.      Marked ``total

### Community 94 - "Community 94"
Cohesion: 1.0
Nodes (1): Build a fresh DiagnosticState with required fields populated.      Args:

## Knowledge Gaps
- **238 isolated node(s):** `True only when an API key is present and not a placeholder.`, `True when both a Qdrant client and a text embedder are configured.`, `Convert a Qdrant ``ScoredPoint`` (or mock object) to a result dict.          The`, `In-memory async event bus.  Phase 1 placeholder for the eventual NATS JetStream`, `Async fan-out pub/sub keyed by dot-delimited subject.      Handlers are invoked` (+233 more)
  These have ≤1 connection - possible missing edges or undocumented components.
- **Thin community `Community 31`** (2 nodes): `layout.tsx`, `RootLayout()`
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.
- **Thin community `Community 32`** (2 nodes): `handleKey()`, `ChatPanel.tsx`
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.
- **Thin community `Community 33`** (2 nodes): `CameraController()`, `CameraController.tsx`
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.
- **Thin community `Community 34`** (2 nodes): `ExplodedView.tsx`, `ExplodedView()`
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.
- **Thin community `Community 35`** (2 nodes): `XRayToggle.tsx`, `XRayToggle()`
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.
- **Thin community `Community 36`** (2 nodes): `sessionStore.ts`, `newSessionId()`
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.
- **Thin community `Community 37`** (2 nodes): `telemetryStore.ts`, `appendCapped()`
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.
- **Thin community `Community 38`** (2 nodes): `VIN Manifest (manifest.json)`, `Vehicle Profile YAML`
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.
- **Thin community `Community 39`** (1 nodes): `__init__.py`
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.
- **Thin community `Community 40`** (1 nodes): `__init__.py`
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.
- **Thin community `Community 41`** (1 nodes): `__init__.py`
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.
- **Thin community `Community 42`** (1 nodes): `__init__.py`
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.
- **Thin community `Community 43`** (1 nodes): `__init__.py`
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.
- **Thin community `Community 44`** (1 nodes): `Persist a value under ``key``.          Args:             key: Stable identifier`
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.
- **Thin community `Community 45`** (1 nodes): `Fetch the value for ``key`` or ``None`` if it does not exist.          Args:`
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.
- **Thin community `Community 46`** (1 nodes): `Semantic search returning the top-k most relevant items.          Args:`
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.
- **Thin community `Community 47`** (1 nodes): `Execute the tool with validated parameters.          Implementations MUST:`
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.
- **Thin community `Community 48`** (1 nodes): `Open the adapter on ``port`` and run the init handshake.          Args:`
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.
- **Thin community `Community 49`** (1 nodes): `Read the 17-character Vehicle Identification Number via Mode 09.          Return`
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.
- **Thin community `Community 50`** (1 nodes): `Read stored diagnostic trouble codes via Mode 03.          Returns:`
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.
- **Thin community `Community 51`** (1 nodes): `Read a single live parameter via Mode 01.          Args:             pid: Two-ch`
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.
- **Thin community `Community 52`** (1 nodes): `Close the adapter cleanly. Idempotent.`
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.
- **Thin community `Community 53`** (1 nodes): `__init__.py`
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.
- **Thin community `Community 54`** (1 nodes): `__init__.py`
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.
- **Thin community `Community 55`** (1 nodes): `__init__.py`
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.
- **Thin community `Community 56`** (1 nodes): `__init__.py`
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.
- **Thin community `Community 57`** (1 nodes): `Concatenate every hex byte across all lines of an ELM327 reply.          Tolerat`
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.
- **Thin community `Community 58`** (1 nodes): `Decode a 2-byte DTC pair into a P/C/B/U code string.          First nibble of ```
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.
- **Thin community `Community 59`** (1 nodes): `__init__.py`
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.
- **Thin community `Community 60`** (1 nodes): `Return the cleaned heading text if *line* is a section header, else None.`
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.
- **Thin community `Community 61`** (1 nodes): `True if the real model weights are in memory.`
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.
- **Thin community `Community 62`** (1 nodes): `True if the real model weights are in memory.`
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.
- **Thin community `Community 63`** (1 nodes): `__init__.py`
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.
- **Thin community `Community 64`** (1 nodes): `__init__.py`
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.
- **Thin community `Community 65`** (1 nodes): `__init__.py`
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.
- **Thin community `Community 66`** (1 nodes): `__init__.py`
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.
- **Thin community `Community 67`** (1 nodes): `next.config.ts`
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.
- **Thin community `Community 68`** (1 nodes): `postcss.config.mjs`
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.
- **Thin community `Community 69`** (1 nodes): `tailwind.config.ts`
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.
- **Thin community `Community 70`** (1 nodes): `PartTooltip.tsx`
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.
- **Thin community `Community 71`** (1 nodes): `sceneStore.ts`
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.
- **Thin community `Community 72`** (1 nodes): `A diagnostic trouble code as decoded from OBD-II Mode 03 / 07 / 0A.`
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.
- **Thin community `Community 73`** (1 nodes): `A single sample from an OBD-II PID or CAN signal.`
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.
- **Thin community `Community 74`** (1 nodes): `A statistical anomaly detected by the sensor agent.`
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.
- **Thin community `Community 75`** (1 nodes): `A candidate root-cause hypothesis with confidence and evidence.`
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.
- **Thin community `Community 76`** (1 nodes): `One step in a repair / troubleshooting procedure.`
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.
- **Thin community `Community 77`** (1 nodes): `Technician feedback on a diagnosis.`
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.
- **Thin community `Community 78`** (1 nodes): `One row of the per-session audit log.`
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.
- **Thin community `Community 79`** (1 nodes): `The full state object threaded through every LangGraph node.      Marked ``total`
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.
- **Thin community `Community 80`** (1 nodes): `Build a fresh DiagnosticState with required fields populated.      Args:`
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.
- **Thin community `Community 81`** (1 nodes): `Liveness probe. Returns ``{"status": "ok"}``.`
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.
- **Thin community `Community 82`** (1 nodes): `WebSocket bridge — delegates to the JSON-RPC handler.`
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.
- **Thin community `Community 83`** (1 nodes): `Inject a named fault into the ELM327 simulator.      Available fault names:`
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.
- **Thin community `Community 84`** (1 nodes): `Return the current simulator state (active fault, etc.).`
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.
- **Thin community `Community 85`** (1 nodes): `Return bridge wiring status for local debugging.`
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.
- **Thin community `Community 86`** (1 nodes): `A diagnostic trouble code as decoded from OBD-II Mode 03 / 07 / 0A.`
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.
- **Thin community `Community 87`** (1 nodes): `A single sample from an OBD-II PID or CAN signal.`
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.
- **Thin community `Community 88`** (1 nodes): `A statistical anomaly detected by the sensor agent.`
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.
- **Thin community `Community 89`** (1 nodes): `A candidate root-cause hypothesis with confidence and evidence.`
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.
- **Thin community `Community 90`** (1 nodes): `One step in a repair / troubleshooting procedure.`
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.
- **Thin community `Community 91`** (1 nodes): `Technician feedback on a diagnosis.`
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.
- **Thin community `Community 92`** (1 nodes): `One row of the per-session audit log.`
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.
- **Thin community `Community 93`** (1 nodes): `The full state object threaded through every LangGraph node.      Marked ``total`
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.
- **Thin community `Community 94`** (1 nodes): `Build a fresh DiagnosticState with required fields populated.      Args:`
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.

## Suggested Questions
_Questions this graph is uniquely positioned to answer:_

- **Why does `DiagnosticState` connect `Community 2` to `Community 1`, `Community 3`, `Community 8`, `Community 13`, `Community 14`?**
  _High betweenness centrality (0.115) - this node is a cross-community bridge._
- **Why does `DiagnosticAgent` connect `Community 1` to `Community 2`, `Community 3`, `Community 6`, `Community 8`, `Community 10`, `Community 11`?**
  _High betweenness centrality (0.077) - this node is a cross-community bridge._
- **Why does `ELM327Simulator` connect `Community 2` to `Community 7`?**
  _High betweenness centrality (0.057) - this node is a cross-community bridge._
- **Are the 167 inferred relationships involving `DiagnosticState` (e.g. with `DiagnosticAgent` and `Diagnostic agent — root-cause analysis from DTCs, sensors, and KG patterns.  Pip`) actually correct?**
  _`DiagnosticState` has 167 INFERRED edges - model-reasoned connections that need verification._
- **Are the 127 inferred relationships involving `LLMResponse` (e.g. with `GeminiAdapter` and `Google Gemini adapter — thin wrapper around LiteLLM.  Uses the Google AI Studio`) actually correct?**
  _`LLMResponse` has 127 INFERRED edges - model-reasoned connections that need verification._
- **Are the 101 inferred relationships involving `DiagnosticAgent` (e.g. with `AgentInterface` and `DiagnosticState`) actually correct?**
  _`DiagnosticAgent` has 101 INFERRED edges - model-reasoned connections that need verification._
- **Are the 98 inferred relationships involving `TroubleshootAgent` (e.g. with `AgentInterface` and `DiagnosticState`) actually correct?**
  _`TroubleshootAgent` has 98 INFERRED edges - model-reasoned connections that need verification._