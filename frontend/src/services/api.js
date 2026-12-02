import axios from "axios";

const api = axios.create({
  baseURL: "/api",
  withCredentials: true,
  headers: {
    "Content-Type": "application/json",
  },
});

let csrfToken = "";

api.interceptors.request.use((config) => {
  if (["post", "put", "patch", "delete"].includes(
    String(config.method || "").toLowerCase()
  )) {
    config.headers["X-CSRF-Token"] = csrfToken;
  }
  return config;
});

export const setCsrfToken = (token) => {
  csrfToken = typeof token === "string" ? token : "";
};

export const getAuthSession = async () => {
  const response = await api.get("/auth/me");
  setCsrfToken(response.data.csrf_token);
  return response.data;
};

export const login = async (email, password) => {
  const response = await api.post("/auth/login", { email, password });
  setCsrfToken(response.data.csrf_token);
  return response.data;
};

export const logout = async () => {
  const response = await api.post("/auth/logout");
  setCsrfToken(response.data.csrf_token);
  return response.data;
};

// ==================== JOBS API ====================


export const getJobs = async (
  keyword = "",
  location = "Bengaluru",
  days = 1
) => {
  const response = await api.get("/jobs/", {
    params: {
      keyword,
      location,
      days,
    },
  });

  return response.data;
};

// ==================== PROFILE API ====================

export const getProfile = async () => {
  const response = await api.get("/profile/");
  return response.data;
};

export const getDemoJobs = async () => {
  const response = await api.get("/demo/jobs/");
  return response.data;
};

export const getDemoProfile = async () => {
  const response = await api.get("/demo/profile/");
  return response.data;
};

export const getDemoSavedJobs = async () => {
  const response = await api.get("/demo/saved-jobs/");
  return response.data;
};

export const getDemoApplications = async () => {
  const response = await api.get("/demo/applications/");
  return response.data;
};

export const saveProfile = async (profileData) => {
  const response = await api.post("/profile/", profileData);
  return response.data;
};

// ==================== SAVED JOBS API ====================

export const getSavedJobs = async () => {
  const response = await api.get("/saved-jobs/");
  return response.data;
};

export const saveJob = async (jobData) => {
  const response = await api.post("/saved-jobs/", jobData);
  return response.data;
};

export const deleteSavedJob = async (savedJobId) => {
  const response = await api.delete(`/saved-jobs/${savedJobId}`);
  return response.data;
};

// ==================== APPLICATIONS API ====================

// Get all applications
export const getApplications = async () => {
  const response = await api.get("/applications/");
  return response.data;
};

// Add a job to the application tracker
export const createApplication = async (applicationData) => {
  const response = await api.post("/applications/", applicationData);
  return response.data;
};

// Update application status or notes
export const updateApplication = async (applicationId, data) => {
  const response = await api.patch(
    `/applications/${applicationId}`,
    data
  );
  return response.data;
};

// Delete an application
export const deleteApplication = async (applicationId) => {
  const response = await api.delete(
    `/applications/${applicationId}`
  );
  return response.data;
};

export default api;