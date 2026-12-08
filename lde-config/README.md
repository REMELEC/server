# LDE configuration

The YAML files in this directory are local deployment settings. They are excluded from Git and the Docker build context because `credentials.yml` can contain administrator and resource credentials.

Edit `configuration.yml`, `laboratories.yml` or `resources.yml` here, then recreate `web` and `worker` to sync those files into the persistent LDE deployment volume: `docker compose up -d --force-recreate web worker`. `credentials.yml` is copied only by the initialization service; use the LDE credentials CLI to change passwords.