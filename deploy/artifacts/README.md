The deploy workflow copies the latest `artifacts` branch (models, site scores, model cards) here
before building the container. If this folder holds only this README, the image builds a
synthetic demo instead, labelled "Demo data" in the app.
