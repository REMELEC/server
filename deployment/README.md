# Deployment composition

The root Compose files remain the base deployment configuration. Optional
overlays live under [`compose/`](compose/); the Analog Lab image overlay
deploys a prebuilt local image without changing the existing build-based path.
