// All user-facing text lives here, so the UI can be translated later.
export const copy = {
  appName: "Oukitel Assistant",
  battery: "Battery",
  input: "Input",
  output: "Output",
  waiting: "Waiting for the Station…",
  link: {
    connecting: "Connecting…",
    reconnecting: "Reconnecting…",
  },
  connection: {
    online: "Live",
    stale: "No data",
    offline: "Station offline",
  },
  updatedAgo: (ago: string) => `updated ${ago}`,
  theme: {
    toLight: "Switch to light theme",
    toDark: "Switch to dark theme",
  },
} as const;
