import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";

import ProtectedRoute from "./components/ProtectedRoute";
import AuthProvider from "./context/AuthContext";
import AdminAuditLogPage from "./pages/AdminAuditLogPage";
import AdminCategoriesPage from "./pages/AdminCategoriesPage";
import AdminComplaintsPage from "./pages/AdminComplaintsPage";
import AdminDepartmentsPage from "./pages/AdminDepartmentsPage";
import AdminEscalationsPage from "./pages/AdminEscalationsPage";
import AdminUsersPage from "./pages/AdminUsersPage";
import ComplaintDetailsPage from "./pages/ComplaintDetailsPage";
import DashboardPage from "./pages/DashboardPage";
import ForbiddenPage from "./pages/ForbiddenPage";
import HomePage from "./pages/HomePage";
import LoginPage from "./pages/LoginPage";
import MyComplaintsPage from "./pages/MyComplaintsPage";
import NotificationsPage from "./pages/NotificationsPage";
import OfficerComplaintsPage from "./pages/OfficerComplaintsPage";
import OfficerEscalationsPage from "./pages/OfficerEscalationsPage";
import ProfilePage from "./pages/ProfilePage";
import RegisterPage from "./pages/RegisterPage";
import ReportComplaintPage from "./pages/ReportComplaintPage";
import WorkerTasksPage from "./pages/WorkerTasksPage";

export default function App() {
  return (
    <BrowserRouter>
      <AuthProvider>
        <Routes>
          <Route path="/" element={<HomePage />} />
          <Route path="/login" element={<LoginPage />} />
          <Route path="/register" element={<RegisterPage />} />
          <Route
            path="/citizen"
            element={
              <ProtectedRoute roles={["CITIZEN"]}>
                <DashboardPage />
              </ProtectedRoute>
            }
          />
          <Route
            path="/admin"
            element={
              <ProtectedRoute roles={["ADMIN"]}>
                <DashboardPage />
              </ProtectedRoute>
            }
          />
          <Route
            path="/officer"
            element={
              <ProtectedRoute roles={["OFFICER"]}>
                <DashboardPage />
              </ProtectedRoute>
            }
          />
          <Route
            path="/worker"
            element={
              <ProtectedRoute roles={["WORKER"]}>
                <DashboardPage />
              </ProtectedRoute>
            }
          />
          <Route
            path="/citizen/report"
            element={
              <ProtectedRoute roles={["CITIZEN"]}>
                <ReportComplaintPage />
              </ProtectedRoute>
            }
          />
          <Route
            path="/citizen/complaints"
            element={
              <ProtectedRoute roles={["CITIZEN"]}>
                <MyComplaintsPage />
              </ProtectedRoute>
            }
          />
          <Route
            path="/admin/complaints"
            element={
              <ProtectedRoute roles={["ADMIN"]}>
                <AdminComplaintsPage />
              </ProtectedRoute>
            }
          />
          <Route
            path="/admin/escalations"
            element={
              <ProtectedRoute roles={["ADMIN"]}>
                <AdminEscalationsPage />
              </ProtectedRoute>
            }
          />
          <Route
            path="/admin/users"
            element={
              <ProtectedRoute roles={["ADMIN"]}>
                <AdminUsersPage />
              </ProtectedRoute>
            }
          />
          <Route
            path="/admin/departments"
            element={
              <ProtectedRoute roles={["ADMIN"]}>
                <AdminDepartmentsPage />
              </ProtectedRoute>
            }
          />
          <Route
            path="/admin/categories"
            element={
              <ProtectedRoute roles={["ADMIN"]}>
                <AdminCategoriesPage />
              </ProtectedRoute>
            }
          />
          <Route
            path="/admin/audit-log"
            element={
              <ProtectedRoute roles={["ADMIN"]}>
                <AdminAuditLogPage />
              </ProtectedRoute>
            }
          />
          <Route
            path="/officer/complaints"
            element={
              <ProtectedRoute roles={["OFFICER"]}>
                <OfficerComplaintsPage />
              </ProtectedRoute>
            }
          />
          <Route
            path="/officer/escalations"
            element={
              <ProtectedRoute roles={["OFFICER"]}>
                <OfficerEscalationsPage />
              </ProtectedRoute>
            }
          />
          <Route
            path="/worker/complaints"
            element={
              <ProtectedRoute roles={["WORKER"]}>
                <WorkerTasksPage />
              </ProtectedRoute>
            }
          />
          {/* Shared details: any authenticated role; backend scopes access. */}
          <Route
            path="/complaints/:id"
            element={
              <ProtectedRoute>
                <ComplaintDetailsPage />
              </ProtectedRoute>
            }
          />
          <Route
            path="/notifications"
            element={
              <ProtectedRoute>
                <NotificationsPage />
              </ProtectedRoute>
            }
          />
          <Route
            path="/profile"
            element={
              <ProtectedRoute>
                <ProfilePage />
              </ProtectedRoute>
            }
          />
          <Route path="/forbidden" element={<ForbiddenPage />} />
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
      </AuthProvider>
    </BrowserRouter>
  );
}
