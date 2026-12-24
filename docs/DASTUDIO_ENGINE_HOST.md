# DA Studio independent engine host (protocol v1)

DASketch 1.3.2 and DAcad 1.7.2 use a separately installed and independently updatable DA Studio engine.
The host source here contains Qt menus and rendering, CAD peer linkage, a signed-engine
verifier and a neutral JSON process bridge. The engine is not imported as Python modules
or loaded into the host process. The host does not send file paths or CAD control tokens
to the engine. It sends document geometry and approved category state over stdin/stdout.

The engine request envelope is UTF-8 JSON:
`{"schema":"dastudio.engine.rpc.v1","id":1,"operation":"analyze","params":{...}}`
Response:
`{"schema":"dastudio.engine.rpc.v1","id":1,"ok":true,"result":...}`
or `{"schema":"dastudio.engine.rpc.v1","id":1,"ok":false,"error":{"code":"...","message":"..."}}`.
A process handles one request and exits. Successful exit is 0; invalid requests 2;
internal errors 1. Operations are analyze, normalize, selective_status, selective_compose,
analyze_scoped, validate_levels, and registered_entities. See the public host wrapper
signatures in plugins/dastudio_link for concrete parameter contracts.

Windows release x64:
1. Build the normal host bundle with the validated Windows Python/native dependencies.
2. Obtain the signed engine 0.2.0 directory containing DAStudioEngine.exe, the three
   identified runtime DLLs, LICENSE.txt, NOTICE.txt, manifest.json and manifest.sig,
   and the independent DAStudioAddonUpdater.exe.
3. Use scripts/build_dasketch_windows.ps1 -DAStudioEngine <folder> -DAStudioUpdater <exe>
   (plus the usual Python/ISCC arguments). The script verifies the engine before packaging.
4. The installed baseline engine folder is beside DASketch.exe under DAStudioEngine.
   Newer compatible signed engine versions are selected from the common per-user DAStudio
   Addon directory on restart. All manifest files are checked exactly; altered, missing,
   incompatible or unsigned updates cannot run. The host falls back to its signed
   baseline engine, and gives a clear error if no valid engine is available.

Help > DA Studio 업데이트 invokes the independent updater. DA Studio toolbars contain
design commands only. CAD is the master; explicit selected-category sync writes only to
the Sketch working model. Both programs reuse the authenticated existing CAD peer for
the source drawing. Disconnect/reconnect retains the same process and working model.
