# Q-Copilot for QGIS

**Q-Copilot** (`q_copilot`) is a standalone, cross-platform multi-provider geospatial AI copilot for **QGIS 3.28 – 4.99** (Qt5 & Qt6) on **Windows, macOS, and Linux**, distributed under `GPL-2.0-or-later` with **zero mandatory external `pip` dependencies**.

## Key Capabilities
- **Multi-Provider AI & Image Vision**: Direct OpenAI-compatible SSE streaming to OpenRouter, Google Gemini, OpenAI, and local/LAN Ollama, LM Studio, or vLLM gateways with zero third-party cloud relay or telemetry.
- **Gold-Standard Spatial Intelligence Harness**: Automatic local UTM & multi-zone Equal-Area CRS advisor (with SRGI2013 awareness), Anti-MAUP intensive vs. extensive spatial aggregation, DE-9IM predicate enforcement, ColorBrewer 2.0 perceptual styling, cartographic layer ordering on request (`Point -> Line -> Polygon -> Raster -> Basemap`), Symbolic Cartographic QA (even on text-only models), and OGC GeoPackage + SLD + ISO 19157-1 lineage export.
- **Works Like a QGIS User**: Sees the active layer, selection, and Map Canvas view; edits features, runs the Field Calculator, manages fields, changes Layer Properties and raster symbology, identifies and measures, navigates the map and its spatial bookmarks, makes print layouts with a north arrow and a line naming the data source, date and CRS, and opens or saves projects. Edits stay in the layer's edit buffer (undo with `Ctrl+Z`) until you save, and PyQGIS code is opened in the QGIS Python Console for you to review and run.
- **Open Data in One Call**: Administrative boundaries (geoBoundaries, BIG / Ina-Geoportal), Copernicus DEM, ESA WorldCover, GHSL population, USGS / BMKG earthquakes, and Open-Meteo weather, clipped to your area with license and attribution stored in the layer metadata. A tile that cannot be downloaded stops with an error instead of becoming sea or elevation 0, USGS earthquakes include the whole end date (UTC) and say when the 5,000 event limit is reached, and OSM Overpass loads points, lines and polygons as separate layers, with boundary and multipolygon relations as polygons. Give an output folder for data you want to keep: the temp folder may be emptied by the system.
- **Direct QGIS `Layers` Panel Drag-and-Drop & Contextual Multi-Quote**: Drag single layers, multi-selections, or Layer Groups from the QGIS `Layers` panel straight into your prompt at the cursor (`@LayerName` / `@[Layer With Spaces]`), and quote any assistant finding in 1 click.
- **Connected Folders & QGIS Browser Connections Bridge**: Explicit `Active` + `Read-Only` / `Read & Write` governance for local GIS folders (with Windows NTFS lock protection) and all 13 saved QGIS Browser connection families (PostGIS, MS SQL, Oracle, SpatiaLite, WMS/WMTS, WFS/OGC API-Features, WCS, STAC, XYZ, Vector Tiles, ArcGIS REST, Cloud VSI, 3D Scenes, and SensorThings) with zero credential exposure via `QgsAuthManager`.

## Installation
1. **Get the plugin.** In QGIS, open **Plugins -> Manage and Install Plugins...** and search for *Q-Copilot*. If it is not listed, download the ZIP from its [page in the QGIS plugin repository](https://plugins.qgis.org/plugins/q_copilot/), then use **Install from ZIP** in the same dialog. Do not install the **Code -> Download ZIP** file from GitHub: its folder name is not a valid plugin name.
2. **Open the panel** from the toolbar, from **Plugins -> Q-Copilot**, or with `Ctrl+Shift+G`. It opens by itself the first time; after that it opens when QGIS starts only if you left it open.
3. **Connect an AI model**, as described below.

## Connect an AI model
Q-Copilot does not include an AI model. Use a cloud provider with your own API key, or a model that runs on your computer.

### Cloud provider (OpenRouter, Google Gemini, OpenAI)
1. Create an API key on the provider's website. The provider bills you for usage under its own terms.
2. In the panel, click **API Profiles** and select the provider in the list.
3. Paste the key in **API Key**. Click **Fetch /models** to choose a model, or type its ID in **Model ID**.
4. Click **Test Connection**, then **Save & Set Active**.

For another OpenAI-compatible service, click **+ New**, set **Provider Type** to *Custom OpenAI-Compatible Endpoint*, and enter its **Base URL**.

### Local model (Ollama, LM Studio, vLLM)
1. Install the model server and download a model that supports tool calling, for example `ollama pull qwen2.5-coder:7b`.
2. In **API Profiles**, select **Local Ollama / vLLM**. The default **Base URL** is Ollama's, `http://127.0.0.1:11434/v1`; LM Studio normally uses `http://127.0.0.1:1234/v1`. No API key is needed.
3. Choose the model, click **Test Connection**, then **Save & Set Active**.

Small local models make more mistakes with tools than large ones, and speed depends on your computer.

### Model options
- **Supports Function Tools** must be on, and the model must support it, for the AI to work in QGIS instead of only answering in text.
- **Image Vision** sends map renders and attached images to the model. Turn it off for text-only models.
- **Temperature** set to *Default* sends no temperature, so the provider's default applies; some models accept no other value. **Max Tokens** 0 sends no limit.
- **Base URL** must start with `https://` for an internet address. `http://` is accepted only for this computer and the local network, because the key and the chat would otherwise travel unencrypted.

## Using Q-Copilot
Type a request and press `Enter`. Type `@` to mention a layer, or drag layers from the **Layers** panel into the message. You can also type `geo <request>` in the QGIS Locator Bar (`Ctrl+K`).

Examples:
- *What layers are in this project, and do they all use the same CRS?*
- *Buffer @Roads by 100 m and clip the result to @District.*
- *Check @Parcels for overlaps and gaps.*
- *Style @Population as a choropleth on the density field, with labels.*
- *Load the administrative boundaries and elevation for the current map view.*

Controls under the message box:

| Control | Options |
|---|---|
| Permission | **Ask (RO)**: reads and advises, changes nothing. **Careful** (default): asks before each change, with **Allow Once**, **Allow for Session** (this tool and action only) or **Deny**. Deleting, overwriting and saving edits are asked every time. **Autopilot**: makes changes without asking, with the exceptions below. |
| Effort | How many steps the AI may take per request: **Low** (6), **Medium** (14, default), **High** (28), **Max** (45). More steps use more tokens. |
| **+** | Attach files, images or layers, and open **Folders** and **Data Connections**. |

- **Folders and Data** decide where the AI's folder and database tools work. Use **Folders** to connect a folder and **Data** to activate a QGIS Browser connection, each as *Read-Only* or *Read & Write*. Your home folder, its parent folders and settings folders such as AppData cannot be connected; connect a project folder instead. SQL on a data connection only reads unless the connection is *Read & Write*, and Processing tools cannot write into a *Read-Only* connection or folder.
- **Some steps are asked every time**, also in *Autopilot*. Q-Copilot asks before a step would:
  - throw away unsaved work, such as your edits, a temporary layer, or an unsaved project. The question lists what would be lost;
  - open or write a file outside your connected folders. The question shows the path;
  - run Python code, start another program, or send a file to a web address through a Processing tool. Normal raster calculator formulas and SQL texts are not asked about.
- **Existing files and GeoPackage tables** are not replaced by an export, a saved style, a text file, a Processing output, or a copied or moved file, unless overwriting is explicitly requested. Exporting to an existing GeoPackage adds a table and leaves the other tables alone. Files that the AI deletes go to the Recycle Bin (Trash).
- **Quality checks (GeoQC)** end with a verdict: PASS, FAIL, or PARTIAL when no error was found but not everything could be checked. Repairs go to a new layer, and doubtful places are pinned in `QC_Review_<layer>` for you to check. Road repair also splits roads where they cross. It cannot tell a flyover from a junction, so check those pins.
- **Your layouts and styles** are kept too. A new print layout gets a number behind its name when that name is taken. Styling and labelling change only the settings you ask for, so your classes and other settings stay. Thematic maps draw every feature: empty values as *No data* and values past the colour limit as *Other values*. The layer order changes only when you ask for it.
- **Undo** puts back what the AI changed in its last task: layers it added or removed (with the same layer IDs, so joins, map themes and layouts keep working), the style, filter, name, visibility and CRS of layers, print layouts, and the project CRS. It first lists what will change and asks. What you changed yourself after the AI stays as it is, and each click goes back one AI task. Unsaved edits in layers are not touched (undo those with `Ctrl+Z`), and edits already saved to a file or database, exported files and deleted files are not reverted. Keep a backup of important data.
- **Stop** ends the task at once, also during a long Processing tool or while the model is still answering. **Deny** on a question is final: the AI does not try that step another way, and tells you what was not done.
- **When the provider is busy** (HTTP 429, 502, 503 or 504), Q-Copilot waits and tries again, up to 3 times. A setting that the model does not accept, such as temperature, is left out and the request is sent again. An answer cut off by the model's length limit says so.
- **Chats are kept per project** on this computer, in your QGIS profile folder, and come back when you open the project. Use **⋯** next to the chat list to rename a chat, export it to Markdown, or delete it. Images are not kept in saved chats. A task keeps running and answers in its own chat while you open another chat. Links in answers open in your browser; a link to a file opens its folder.
- **Python code written by the AI** runs only after you have seen it. It opens in the QGIS Python Console editor for you to review and run. The only exceptions are Processing tools that can run code themselves, such as *Advanced Python field calculator* and the GDAL *Raster calculator*: Q-Copilot shows the code and asks first.

## Where your data is processed
**GIS processing runs on your computer.** Overlays, buffers, GeoQC, styling, layouts and exports are done by QGIS itself. The AI model only decides which tool to run and with which settings. Layers that come from a database or web service are still read from that server.

**The AI model runs where your profile points:** the provider's servers for a cloud profile, or your own computer for a local one. Q-Copilot talks to it directly, with no relay server and no telemetry.

| Sent to the AI model | Not sent automatically |
|---|---|
| Your messages and the chat history | Your data files as a whole |
| Project summary with every message: project file path, layer names, CRS, field names, feature counts, map extent | Full geometry of layers and processing results |
| Results of the tools it uses, for example attribute rows (up to 500 per call), statistics, coordinates, or the contents of a file it reads | Files and databases the AI has not opened |
| Map renders and attached images, when **Image Vision** is on | |

- **Ask mode is not a privacy setting.** It prevents changes, but what the AI reads is still sent to the model.
- **For confidential data**, use a local model on your own computer. Basemaps, geocoding, OpenStreetMap, STAC and open datasets still contact their own online services, so avoid those tools too.
- **API keys are saved encrypted in QGIS Authentication**, protected by the QGIS master password: QGIS asks for it the first time a key is saved or used in a session. Keys saved by an older version are moved there the first time they are used. If QGIS Authentication is not available, the key is kept unencrypted in your QGIS user settings, and Q-Copilot tells you so. On a shared computer, use a separate user account and a key you can revoke.

## Troubleshooting
| Problem | What to do |
|---|---|
| *Profile ... is incomplete* | Open **API Profiles** and fill in the API key and model. |
| Connection test fails | Check the key, Base URL and model ID, and your credit with the provider. Behind a proxy, set it in **Settings -> Options -> Network**. Q-Copilot uses that proxy, except for addresses on this computer and the local network and those in its exclusion list. |
| *could not be read from QGIS Authentication* | Enter the QGIS master password when QGIS asks for it, or type the key again in **API Profiles**. |
| A local model does not respond | Start the model server, and check that the Base URL ends in `/v1` and the model is downloaded. |
| The AI only describes steps, or the task is marked *Incomplete* | Use a model with tool calling and turn on **Supports Function Tools**. |
| A tool *requires write permission* | Switch **Permission** from *Ask* to *Careful*. |
| *Limit of ... steps reached* | Click the chip to continue, or raise **Effort**. |
| `CRS_GUARD` | The layer is in degrees, so metres would be misread. Ask the AI to reproject it first. |
| `SPATIAL_DISJOINT_UNSOLVABLE` | The two layers do not overlap. Check that each has the right CRS. Difference, joins and *disjoint* selections still run, with a warning. |
| `AMBIGUOUS_LAYER` | Several layers in the project have the name the AI used. The message lists them with their IDs; ask the AI to use the layer ID, or rename one layer. |
| `READ_ONLY_TARGET` | A Processing tool would write into a connection or folder that is *Read-Only*. Write the result to a new file, or set the target to *Read & Write*. |
| `PREFLIGHT_FAILED` | The safety check before the step failed, so the step did not run. Check the layer and its CRS, then ask again. |
| Access to a file is denied | Add its folder in **Folders**, with *Read & Write* if files must be saved. |

Report other problems on the [issue tracker](https://github.com/bakhtiarif/Q_Copilot/issues). Remove API keys and confidential data first.

AI results can be wrong. Check the CRS, parameters and output before using them for a decision.

## Using it outside Indonesia
Q-Copilot works with data from any country: the suggested UTM zone is calculated from the location of your data. The AI answers in the language you write in, while the panel and reports are in English. Some features are specific to Indonesia: the GeoQC presets, the SRGI2013 datum note, and the BMKG and BIG datasets. For other national datums, such as ETRS89, NAD83 or GDA2020, tell the AI which EPSG code to use.

## Development
- Run the tests from the plugin folder with QGIS's Python, for example `python-qgis-ltr.bat -m unittest discover -s tests -t .`
- Build the ZIP from a commit with `git archive --format=zip --prefix=q_copilot/ -o ../q_copilot.zip HEAD`. The `tests` folder is left out.
- Shared code: the files listed in `shared_code.json` must be identical in Q-Copilot MCP and Q-Copilot. Keep both repositories in one folder (`mcp_q_copilot` and `q_copilot`), edit a shared file in either one, then run `python dev/sync_shared.py --write` to copy it to the other. Without `--write` the script only checks. If the same file was edited in both, it stops; choose a side with `--from <folder>`. What differs between the plugins (name, logger, folder names) belongs in `core/brand.py`. `tests/test_shared_code.py` fails when a shared file was changed without a sync.

To let an external agent such as Claude Code or Antigravity operate QGIS instead, see [Q-Copilot MCP](https://github.com/bakhtiarif/qcopilot_mcp).

## Authorship & Acknowledgments
- Authored and maintained by **Bakhtiar Arif**, developed with AI-assisted engineering and human geospatial review.
- Spatial quality-control rules and scoring policies in the topology audit tools are adapted from [GeoQC](https://github.com/nandaisnanda/GeoQC) by Ananda Gunawan (MIT License).
