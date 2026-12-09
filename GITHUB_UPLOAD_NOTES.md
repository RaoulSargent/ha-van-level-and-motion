# GitHub upload notes

Repository name: `ha-van-level-and-motion`

The source archive contained the existing app URL
`https://github.com/RaoulSargent/ha-van-level-motion`; this package therefore uses
the GitHub owner `RaoulSargent` and the proposed new repository name
`ha-van-level-and-motion`. Change the URLs and GHCR image name if that owner or
repository name is not correct.

Create a new **public** GitHub repository named `ha-van-level-and-motion`.
Do not initialise it with a README, licence, or .gitignore because those files are
already included here. Upload the contents of this folder to the repository root.

GitHub Actions will build the ARM64 app image on pushes to `main` and on manual runs.
The first successful build publishes:
- `ghcr.io/raoulsargent/ha-van-level-and-motion:0.8.2`
- `ghcr.io/raoulsargent/ha-van-level-and-motion:latest`

After the first successful publish, open the GHCR package settings and change package
visibility to **Public**. Home Assistant installations must be able to pull the image
without GitHub credentials.

The new app slug is `ha_van_level_and_motion`, matching the app folder. This is not
an in-place rename of the old local app slug `bmi160_test`. The old Pi 3B development
app should remain untouched; install this separately on the production Pi 4.
