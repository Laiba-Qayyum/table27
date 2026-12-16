export type Role = "user" | "admin";

export interface User {
  id: string;
  email: string;
  role: Role;
}

export interface AuthResponse {
  access_token: string;
  expires_in: number;
  user: User;
}

export interface Venue {
  id: string;
  slug: string;
  name: string;
  area: string;
  description: string;
  event_starts_at: string;
}

export interface VenueTable {
  id: string;
  label: string;
  capacity: number;
  price_cents: number;
  zone: string;
  x: number;
  y: number;
}

export type TableStateName = "available" | "held" | "booked";

export interface TableState {
  table_id: string;
  state: TableStateName;
}

export interface QueueStatus {
  admitted: boolean;
  position: number;
  degraded: boolean;
}

export type BookingStatus =
  | "held"
  | "confirmed"
  | "expired"
  | "cancelled"
  | "refund_pending"
  | "refunded";

export interface Booking {
  id: string;
  table_id: string;
  status: BookingStatus;
  amount_cents: number;
  hold_expires_at: string;
  created_at: string;
}

export interface Payment {
  id: string;
  booking_id: string;
  status: "pending" | "succeeded" | "refund_pending" | "refunded" | "failed";
  amount_cents: number;
  currency: string;
  checkout_url: string | null;
}

export interface Ticket {
  id: string;
  booking_id: string;
  venue_name: string;
  table_label: string;
  qr_payload: string;
  scanned_at: string | null;
}

export interface PublicConfig {
  turnstile_site_key: string;
  payment_provider: "mock" | "stripe";
}
