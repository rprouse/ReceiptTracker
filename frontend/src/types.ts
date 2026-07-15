export interface Property { key: string; name: string; }
export interface ReceiptFields {
  date: string | null;
  amount: number | null;
  category: string | null;
  description: string | null;
}
export interface CaptureResponse { id: string; fields: ReceiptFields; }
export interface AppConfig { properties: Property[]; categories: string[]; }
export interface SubmitPayload {
  id: string; property: string; date: string;
  amount: number; category: string; description: string;
}
