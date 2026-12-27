export type UserRole = "CITIZEN" | "ADMIN" | "OFFICER" | "WORKER";

export interface User {
  user_id: number;
  name: string;
  email: string;
  role: UserRole;
  phone: string | null;
  department_id: number | null;
  department_name: string | null;
  is_active: boolean;
  created_at: string;
}

export interface AuthResponse {
  access_token: string;
  token_type: string;
  user: User;
}
