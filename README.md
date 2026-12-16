# Q-Copilot for QGIS

**Q-Copilot** (`q_copilot`) is a standalone, cross-platform multi-provider geospatial AI copilot for **QGIS 3.28 – 4.99** (Qt5 & Qt6) on **Windows, macOS, and Linux**, distributed under `GPL-2.0-or-later` with **zero mandatory external `pip` dependencies**.

## Key Capabilities
- **Multi-Provider AI & Image Vision**: Direct OpenAI-compatible SSE streaming to OpenRouter, Google Gemini, OpenAI, and local/LAN Ollama, LM Studio, or vLLM gateways with zero third-party cloud relay or telemetry.
- **Gold-Standard Spatial Intelligence Harness**: Automatic local UTM & multi-zone Equal-Area CRS advisor (with SRGI2013 awareness), Anti-MAUP intensive vs. extensive spatial aggregation, DE-9IM predicate enforcement, ColorBrewer 2.0 perceptual styling, automatic cartographic layer ordering (`Point -> Line -> Polygon -> Raster -> Basemap`), Symbolic Cartographic QA (even on text-only models), and OGC GeoPackage + SLD + ISO 19157-1 lineage export.
- **Works Like a QGIS User**: Sees the active layer, selection, and Map Canvas view; edits features, runs the Field Calculator, manages fields, changes Layer Properties and raster symbology, identifies and measures, navigates the map, and opens or saves projects. Edits stay in the layer's edit buffer (undo with `Ctrl+Z`) until you save, and PyQGIS code is opened in the QGIS Python Console for you to review and run.
- **Open Data in One Call**: Administrative boundaries (geoBoundaries, BIG / Ina-Geoportal), Copernicus DEM, ESA WorldCover, GHSL population, USGS / BMKG earthquakes, and Open-Meteo weather, clipped to your area with license and attribution stored in the layer metadata.
- **Direct QGIS `Layers` Panel Drag-and-Drop & Contextual Multi-Quote**: Drag single layers, multi-selections, or Layer Groups from the QGIS `Layers` panel straight into your prompt at the cursor (`@LayerName` / `@[Layer With Spaces]`), and quote any assistant finding in 1 click.
- **Connected Folders & QGIS Browser Connections Bridge**: Explicit `Active` + `Read-Only` / `Read & Write` governance for local GIS folders (with Windows NTFS lock protection) and all 13 saved QGIS Browser connection families (PostGIS, MS SQL, Oracle, SpatiaLite, WMS/WMTS, WFS/OGC API-Features, WCS, STAC, XYZ, Vector Tiles, ArcGIS REST, Cloud VSI, 3D Scenes, and SensorThings) with zero credential exposure via `QgsAuthManager`.

## Installation
1. In QGIS, open **Plugins -> Manage and Install Plugins... -> Install from ZIP**.
2. Select `q_copilot.zip` and click **Install Plugin**.
3. Open **Q-Copilot** from the toolbar or **Plugins -> Q-Copilot**, click **API Profiles**, and configure your preferred LLM endpoint and model.

## Authorship & Acknowledgments
- Authored and maintained by **Bakhtiar Arif**, developed with AI-assisted engineering and human geospatial review.
- Spatial quality-control rules and scoring policies in the topology audit tools are adapted from [GeoQC](https://github.com/nandaisnanda/GeoQC) by Ananda Gunawan (MIT License).
