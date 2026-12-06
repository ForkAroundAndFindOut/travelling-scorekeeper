import type { StyleSpecification } from "maplibre-gl"

export const fixtureStyle: StyleSpecification = {
  version: 8,
  name: "Synthetic discovery basemap",
  sources: {
    ground: {
      type: "geojson",
      data: {
        type: "FeatureCollection",
        features: [
          { type: "Feature", properties: {}, geometry: { type: "Polygon", coordinates: [[
            [-105, 30], [-96, 29], [-91, 30], [-85, 29], [-81, 25], [-78, 33],
            [-74, 38], [-67, 45], [-80, 49], [-105, 49], [-105, 30],
          ]] } },
          { type: "Feature", properties: {}, geometry: { type: "Polygon", coordinates: [[
            [-6, 50], [2, 51], [-1, 58], [-5, 57], [-6, 50],
          ]] } },
        ],
      },
    },
    corridors: {
      type: "geojson",
      data: {
        type: "Feature",
        properties: {},
        geometry: {
          type: "MultiLineString",
          coordinates: [
            [[-79.3, 35.6], [-78.91, 35.97], [-78.67, 35.79], [-78.28, 35.56]],
            [[-78.82, 36.16], [-78.73, 35.94], [-78.67, 35.79], [-78.61, 35.52]],
            [[-79.05, 35.79], [-78.85, 35.72], [-78.57, 35.78], [-78.37, 35.97]],
          ],
        },
      },
    },
  },
  layers: [
    { id: "water", type: "background", paint: { "background-color": "#dce9eb" } },
    { id: "land", type: "fill", source: "ground", paint: { "fill-color": "#eceee3", "fill-outline-color": "#becacf" } },
    { id: "corridors", type: "line", source: "corridors", minzoom: 6,
      paint: { "line-color": "#bec9b9", "line-width": 2, "line-opacity": 0.7 } },
  ],
}
