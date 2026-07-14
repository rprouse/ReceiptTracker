export type Screen =
  | { name: "pick-property" }
  | { name: "capture"; property: string }
  | { name: "uploading"; property: string }
  | { name: "done"; property: string; filename: string }
  | { name: "error"; property: string; message: string };
