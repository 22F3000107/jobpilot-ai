<template>
  <div>
    <div
      v-if="showLogin"
      class="auth-overlay"
      role="dialog"
      aria-modal="true"
      aria-labelledby="login-title"
      @click.self="showLogin = false"
    >
      <form class="auth-card" @submit.prevent="handleLogin">
        <button
          type="button"
          class="btn-close float-end"
          aria-label="Close sign in"
          @click="showLogin = false"
        ></button>
        <h2 id="login-title" class="h4 mb-3">Private account</h2>
        <p class="text-muted">
          Sign in to view your private profile and job-search records.
        </p>
        <label class="form-label" for="login-email">Email</label>
        <input
          id="login-email"
          v-model="loginEmail"
          class="form-control mb-3"
          type="email"
          autocomplete="username"
          required
        >
        <label class="form-label" for="login-password">Password</label>
        <input
          id="login-password"
          v-model="loginPassword"
          class="form-control mb-3"
          type="password"
          autocomplete="current-password"
          required
        >
        <div v-if="loginError" class="alert alert-danger" role="alert">
          {{ loginError }}
        </div>
        <button
          class="btn btn-primary w-100"
          type="submit"
          :disabled="loginLoading"
        >
          {{ loginLoading ? "Signing in..." : "Sign in" }}
        </button>
      </form>
    </div>

    <!-- Navigation -->
    <Navbar
      :is-authenticated="isAuthenticated"
      @navigate="handleNavigate"
      @login="showLogin = true"
      @logout="handleLogout"
    />

    <main v-if="activePage === 'dashboard'" class="container py-5">
      <!-- Page Header -->
      <div class="d-flex flex-wrap justify-content-between align-items-center mb-4">
        <div>
          <p class="text-primary fw-semibold mb-2">YOUR CAREER, SIMPLIFIED</p>
          <h1 class="fw-bold">Welcome to JobPilot AI 🚀</h1>
          <p class="text-muted">
            Discover opportunities and manage your job search in one place.
          </p>
        </div>

        <button class="btn btn-primary px-4" @click="loadJobs">
          Refresh Jobs
        </button>
      </div>

       <!-- Statistics -->
<div class="row g-4 mb-5">
  <div class="col-md-3">
    <StatsCard
      title="Jobs Found"
      :value="jobs.length"
      subtitle="Opportunities available"
    />
  </div>

  <div class="col-md-3">
    <StatsCard
      title="Applications Sent"
      :value="totalApplications"
      subtitle="Applications tracked"
    />
  </div>

  <div class="col-md-3">
    <StatsCard
      title="Interviews"
      :value="totalInterviews"
      subtitle="Interviews scheduled"
    />
  </div>

  <div class="col-md-3">
    <StatsCard
      title="Saved Jobs"
      :value="totalSavedJobs"
      subtitle="Jobs saved for later"
    />
  </div>

  <div class="col-md-3">
    <StatsCard
      title="Offers Received"
      :value="totalOffers"
      subtitle="Offers from applications"
    />
  </div>
</div>

      <!-- Reminder Summary -->
<div class="row g-4 mb-5">
  <div class="col-md-4">
    <StatsCard
      title="Overdue Reminders"
      :value="overdueReminders"
      subtitle="Follow-ups past their due date"
    />
  </div>

  <div class="col-md-4">
    <StatsCard
      title="Due Today"
      :value="remindersDueToday"
      subtitle="Follow-ups scheduled for today"
    />
  </div>

  <div class="col-md-4">
    <StatsCard
      title="Upcoming Reminders"
      :value="upcomingReminders"
      subtitle="Future follow-ups"
    />
  </div>
</div>

     <!-- Application Progress -->
<section class="card border-0 shadow-sm p-4 mb-5">
  <h3 class="fw-bold mb-4">Application Progress</h3>

  <div
    v-for="item in applicationStatusCounts"
    :key="item.status"
    class="mb-3"
  >
    <div class="d-flex justify-content-between mb-2">
      <span class="fw-semibold">{{ item.status }}</span>
      <span class="text-muted">{{ item.count }}</span>
    </div>

    <div class="progress" style="height: 10px;">
      <div
        class="progress-bar"
        role="progressbar"
        :style="{
          width: totalApplications
            ? `${(item.count / totalApplications) * 100}%`
            : '0%',
        }"
        :aria-valuenow="item.count"
        aria-valuemin="0"
        :aria-valuemax="totalApplications"
      ></div>
    </div>
  </div>
</section>

      <!-- Search -->
<section id="job-search-section" class="mb-5">
  <h3 class="fw-bold mb-3">Find Your Next Opportunity</h3>

  <div class="card border-0 shadow-sm p-3">
    <div class="row g-3">

      <!-- Keyword -->
      <div class="col-md-4">
        <input
          v-model="keyword"
          type="text"
          class="form-control"
          placeholder="Search job title or skill..."
          @input="scheduleJobSearch"
        />
      </div>

      <!-- Location -->
      <div class="col-md-3">
        <input
          v-model="location"
          type="text"
          class="form-control"
          placeholder="Search location..."
          @input="scheduleJobSearch"
        />
      </div>

      <!-- Job Type -->
      <div class="col-md-3">
        <select
          v-model="jobType"
          class="form-select"
          @change="filterJobs"
        >
          <option value="">All Job Types</option>
          <option value="Internship">Internship</option>
          <option value="Full-time">Full-time</option>
          <option value="Part-time">Part-time</option>
          <option value="Contract">Contract</option>
          <option value="Fresher">Fresher Friendly</option>
        </select>
      </div>

      <!-- Search Button -->
      <div class="col-md-2">
        <button
          class="btn btn-dark w-100"
          @click="loadJobs"
        >
          Search
        </button>
      </div>
       
<div class="row mt-3">
  <!-- Sort Jobs By -->
  <div class="col-md-4">
    <label class="form-label fw-semibold">Sort Jobs By</label>
    <select v-model="sortBy" class="form-select">
      <option value="match">Highest Match</option>
      <option value="match-low">Lowest Match</option>
      <option value="title">Job Title (A–Z)</option>
      <option value="newest">Newest</option>
    </select>
  </div>

  <!-- Minimum Match -->
  <div class="col-md-3">
    <label class="form-label fw-semibold">Minimum Match</label>
    <select v-model="minMatch" class="form-select">
      <option :value="0">All Matches</option>
      <option :value="50">50%+</option>
      <option :value="60">60%+</option>
      <option :value="70">70%+</option>
      <option :value="80">80%+</option>
    </select>
  </div>
</div>

<div class="col-md-3">
  <label class="form-label">Job Age</label>

  <select
    v-model="jobAge"
    class="form-select"
  >
    <option value="1">Last 24 hours</option>
    <option value="3">Last 3 days</option>
    <option value="7">Last 7 days</option>
    <option value="30">Last 30 days</option>
  </select>
</div>

      <!-- Remote Jobs Only -->
<div class="col-md-3 d-flex align-items-end">
  <div class="form-check mb-2">
    <input
      id="remoteOnly"
      v-model="remoteOnly"
      class="form-check-input"
      type="checkbox"
    />
    <label class="form-check-label" for="remoteOnly">
      Remote jobs only
    </label>
  </div>
</div>




    </div>
  </div>
</section>

<div
  v-if="profileError"
  class="alert alert-warning"
  role="status"
>
  {{ profileError }}
</div>
<div
  v-if="isPhase6TestMode"
  class="alert"
  role="status"
>
  PHASE 6 TEST DATA — These are seven previously retrieved Adzuna
  and Greenhouse listings, not live results. Provider discovery remains
  disabled. Saving jobs and marking them as applied are disabled in this mode.
</div>
<div
  v-if="jobProviderFeedback"
  class="alert"
  :class="
    jobProviderFeedback.kind === 'disabled'
      ? 'alert-info'
      : 'alert-warning'
  "
  role="status"
>
  {{ jobProviderFeedback.message }}
</div>

      <!-- Job Listings -->
      <section>
        <div class="d-flex justify-content-between align-items-center mb-4">
          <h3 class="fw-bold mb-0">Recommended Jobs</h3>
          <span class="text-muted">{{ filteredJobs?.length ?? 0 }} jobs</span>
        </div>

        <!-- Loading -->
        <div v-if="loading" class="text-center py-5">
          <div class="spinner-border text-primary" role="status"></div>
          <p class="text-muted mt-3">Loading jobs...</p>
        </div>

        <!-- Error -->
        <div v-else-if="error" class="alert alert-danger">
          {{ error }}
          <button class="btn btn-sm btn-outline-danger ms-3" @click="loadJobs">
            Try Again
          </button>
        </div>

        <!-- Empty State -->
        <div v-else-if="filteredJobs.length === 0" class="text-center py-5">
          <h5>
            {{
              jobProviderFeedback?.kind === "disabled"
                ? "Job discovery disabled"
                : jobProviderFeedback?.kind === "configuration"
                  ? "Provider configuration incomplete"
                  : "No jobs found"
            }}
          </h5>
          <p class="text-muted">
            {{
              ["disabled", "configuration"].includes(
                jobProviderFeedback?.kind
              )
                ? "See the provider status above for setup details."
                : "Try another keyword or location."
            }}
          </p>
        </div>

        <!-- Job Cards -->
        <div v-else class="row g-4">
          <div
  v-for="job in paginatedJobs"
  :key="job.id"
  class="col-md-6 col-lg-4"
>
  <JobCard
   :job="job"
   :is-saved="isJobSaved(job.id)"
   :application-status="getApplicationStatus(job.id)"
   @save="handleSaveJob"
   @view-details="handleViewDetails"
  />
</div>

    <!-- Pagination -->
<div
  v-if="totalPages > 1"
  class="d-flex justify-content-center align-items-center gap-3 mt-4"
>
  <button
    class="btn btn-outline-primary"
    @click="previousPage"
    :disabled="currentPage === 1"
  >
    ← Previous
  </button>

  <span class="fw-semibold">
    Page {{ currentPage }} of {{ totalPages }}
  </span>

  <button
    class="btn btn-outline-primary"
    @click="nextPage"
    :disabled="currentPage === totalPages"
  >
    Next →
  </button>
</div>

        </div>
      </section>

      <!-- Footer -->
      <footer class="text-center text-muted mt-5 pt-4">
        <p>JobPilot AI · Your personal job search assistant</p>
      </footer>
    </main>
    <!-- Saved Jobs Page -->
<main
  v-else-if="activePage === 'saved-jobs'"
  class="container py-5"
>
  <div class="d-flex justify-content-between align-items-center mb-4">
    <div>
      <h1 class="fw-bold">Saved Jobs ⭐</h1>
      <p class="text-muted">
        Keep track of opportunities you want to apply for.
      </p>
    </div>

    <button
      class="btn btn-outline-primary"
      @click="loadSavedJobs"
    >
      Refresh
    </button>
  </div>

  <div v-if="savedJobsLoading" class="text-center py-5">
    <div class="spinner-border text-primary"></div>
    <p class="text-muted mt-3">Loading saved jobs...</p>
  </div>

  <div v-else-if="savedJobsError" class="alert alert-danger">
    {{ savedJobsError }}
  </div>

  <div v-else-if="savedJobs.length === 0" class="text-center py-5">
    <h4>No saved jobs yet</h4>
    <p class="text-muted">
      Visit Find Jobs and save opportunities you're interested in.
    </p>
  </div>

  <div v-else class="row g-4">
    <div
      v-for="job in matchedSavedJobs"
      :key="job.id"
      class="col-md-6 col-lg-4"
    >
      <div class="card border-0 shadow-sm h-100">
        <div class="card-body d-flex flex-column">
          <span
  v-if="job.matchScoreSource === 'current'"
  class="badge bg-success-subtle text-success align-self-start mb-3"
>
  {{ job.displayedMatchScore }}% Current Match
</span>

<span
  v-else-if="job.matchScoreSource === 'saved-time'"
  class="badge bg-secondary-subtle text-secondary align-self-start mb-3"
>
  {{ job.displayedMatchScore }}% Saved-time Match
</span>

<span
  v-else
  class="badge bg-light text-dark align-self-start mb-3"
>
  Complete profile to see match
</span>

          <h5 class="fw-bold">{{ job.title }}</h5>
          <p class="text-muted mb-2">{{ job.company }}</p>

          <p class="text-muted small">
            📍 {{ job.location }} · {{ job.job_type }}
          </p>

          <div class="mb-3">
            <span
              v-for="skill in job.skills || []"
              :key="skill"
              class="badge bg-light text-dark me-2 mb-2"
            >
              {{ skill }}
            </span>
          </div>

          <div class="mt-auto">
            <button
              class="btn btn-success btn-sm me-2"
              @click="handleMarkApplied(job)"
            >
              Mark as Applied
            </button>
            <button
              class="btn btn-outline-danger btn-sm"
              @click="handleDeleteSavedJob(job.id)"
            >
              Remove

              
            </button>
          </div>
        </div>
      </div>
    </div>
  </div>
</main>

<!-- Applications Page -->
<main
  v-else-if="activePage === 'applications'"
  class="container py-5"
>
  <div class="d-flex justify-content-between align-items-center mb-4">
    <div>
      <h1 class="fw-bold">My Applications 📋</h1>
      <p class="text-muted">
        Track your job applications and their progress.
      </p>
    </div>

    <button
      class="btn btn-outline-primary"
      @click="loadApplications"
    >
      Refresh
    </button>
  </div>

  <div v-if="applicationsLoading" class="text-center py-5">
    <div class="spinner-border text-primary"></div>
    <p class="text-muted mt-3">Loading applications...</p>
  </div>

  <div v-else-if="applicationsError" class="alert alert-danger">
    {{ applicationsError }}
  </div>

  <div v-else-if="applications.length === 0" class="text-center py-5">
    <h4>No applications yet</h4>
    <p class="text-muted">
      Save a job and start tracking your applications.
    </p>
  </div>

  <div v-else class="row g-4">
    <div
      v-for="application in applications"
      :key="application.id"
      class="col-md-6 col-lg-4"
    >
      <div class="card border-0 shadow-sm h-100">
        <div class="card-body d-flex flex-column">
          <h5 class="fw-bold">{{ application.title }}</h5>

          <p class="text-muted mb-2">
            {{ application.company }}
          </p>

          <p class="text-muted small">
            📍 {{ application.location || "Location not specified" }}
          </p>

          <p class="small text-muted">
            Applied:
            {{ application.applied_at
              ? new Date(application.applied_at).toLocaleDateString()
              : "Date unavailable" }}
          </p>

          <div class="mb-3">
            <label class="form-label fw-semibold">
              Application Status
            </label>

            <select
              class="form-select"
              :value="application.status"
              @change="handleUpdateApplication(
                application.id,
                $event.target.value
              )"
            >
              <option>Applied</option>
              <option>Assessment</option>
              <option>Interview</option>
              <option>Offer</option>
              <option>Rejected</option>
            </select>
          </div>

          <!-- Application Notes -->
<div class="mb-3">
  <label class="form-label fw-semibold">
    Application Notes
  </label>

  <textarea
    v-model="application.notes"
    class="form-control"
    rows="4"
    placeholder="Add interview details, assessment deadlines, recruiter information..."
  ></textarea>

  <button
    class="btn btn-primary btn-sm mt-2"
    @click="handleSaveNotes(application)"
  >
    Save Notes
  </button>
</div>

<!-- Follow-Up Reminder -->
<div class="mb-3">
  <label class="form-label fw-semibold">
    Follow-Up Reminder
  </label>

  <input
    type="date"
    class="form-control"
    v-model="application.follow_up_date"
  />

  <button
    class="btn btn-outline-primary btn-sm mt-2"
    @click="handleSaveFollowUp(application)"
  >
    Save Reminder
  </button>
</div>

<span
  v-if="application.follow_up_date"
  class="badge mt-2"
  :class="{
    'bg-danger': getReminderStatus(application.follow_up_date) === 'Overdue',
    'bg-warning text-dark': getReminderStatus(application.follow_up_date) === 'Due Today',
    'bg-success': getReminderStatus(application.follow_up_date) === 'Upcoming'
  }"
>
  {{ getReminderStatus(application.follow_up_date) }}
</span>

<!-- Delete Application -->
<div class="mt-auto">
  <button
    class="btn btn-outline-danger btn-sm"
    @click="handleDeleteApplication(application.id)"
  >
    Delete Application
  </button>
</div>
        </div>
      </div>
    </div>
  </div>
</main>

<ProfileForm
  v-else-if="activePage === 'profile'"
  :key="isDemoMode ? 'demo-profile' : 'private-profile'"
  :demo-mode="isDemoMode"
  @profile-saved="handleProfileSaved"
/>

<!-- Job Details Modal -->
<div
  v-if="showJobDetails && selectedJob"
  class="modal fade show d-block"
  tabindex="-1"
  style="background-color: rgba(0, 0, 0, 0.55);"
  @click.self="closeJobDetails"
>
  <div class="modal-dialog modal-lg modal-dialog-centered">
    <div class="modal-content border-0 shadow-lg">

      <!-- Modal Header -->
      <div class="modal-header">
        <div>
          <span class="badge bg-primary-subtle text-primary mb-2">
            {{ selectedJob.job_type }}
          </span>

          <h3 class="modal-title fw-bold mb-1">
            {{ selectedJob.title }}
          </h3>

          <p class="text-muted mb-0">
            {{ selectedJob.company }}
          </p>
        </div>

        <button
          type="button"
          class="btn-close"
          aria-label="Close"
          @click="closeJobDetails"
        ></button>
      </div>

      <!-- Modal Body -->
      <div class="modal-body">

        <!-- Job Information -->
        <div class="row g-3 mb-4">

          <div class="col-md-4">
            <div class="bg-light rounded p-3 h-100">
              <small class="text-muted d-block">Location</small>
              <strong>📍 {{ selectedJob.location }}</strong>
            </div>
          </div>

          <div class="col-md-4">
            <div class="bg-light rounded p-3 h-100">
              <small class="text-muted d-block">Experience</small>
              <strong>{{ selectedJob.experience }}</strong>
            </div>
          </div>

          <div class="col-md-4">
            <div class="bg-light rounded p-3 h-100">
              <small class="text-muted d-block">Your Match</small>
              <strong class="text-success">
                {{ selectedJob.match_score }}%
              </strong>
              <small
  v-if="
    selectedJob.match_breakdown &&
    !selectedJob.match_breakdown.skills.available
  "
  class="text-muted d-block mt-1"
>
  Partial score — job skill information is unavailable.
</small>
            </div>
          </div>

        </div>

        <div class="col-md-4">
  <div class="bg-light rounded p-3 h-100">
    <small class="text-muted d-block">
      Recommendation Suitability
    </small>
    <strong>
      {{ selectedJob.recommendation_suitability_label || "Not assessed" }}
    </strong>
  </div>
</div>

        <!-- Skills -->
        <div class="mb-4">
          <h5 class="fw-bold mb-3">Skills Mentioned</h5>

          <span
            v-for="skill in selectedJob.skills"
            :key="skill"
            class="badge bg-primary-subtle text-primary me-2 mb-2 px-3 py-2"
          >
            {{ skill }}
          </span>
        </div>
        
       
        <!-- Experience Warning -->
        <div
          v-if="getExperienceWarning(selectedJob)"
          class="alert alert-warning mt-3"
        >
          <strong>⚠️ Experience mismatch</strong>
          <p class="mb-0 mt-1">
           {{ getExperienceWarning(selectedJob) }}
          </p>
        </div>


               <!-- Match Breakdown -->
        <div
          v-if="selectedJob.match_breakdown"
          class="mb-4"
        >
         <h5 class="fw-bold mb-3">Match Breakdown</h5>

         <div class="bg-light rounded p-3">

              <!-- Skills Score -->
<div class="d-flex justify-content-between mb-2">
  <span>Skills</span>

  <span v-if="selectedJob.match_breakdown.skills.available">
    <strong>
      {{ selectedJob.match_breakdown.skills.score }}/50
    </strong>
  </span>

  <span v-else class="text-muted">
    Not enough data
  </span>
</div>

<!-- Matched Skills -->
<div
  v-if="
    selectedJob.match_breakdown.skills.matched &&
    selectedJob.match_breakdown.skills.matched.length > 0
  "
  class="mt-3"
>
   <small class="text-success fw-bold d-block mb-2">
     ✓ Matched Skills
   </small>

  <span
    v-for="skill in selectedJob.match_breakdown.skills.matched"
    :key="`matched-${skill}`"
    class="badge bg-success-subtle text-success me-2 mb-2 px-3 py-2"
  >
    {{ skill }}
  </span>
</div>

<!-- Missing Skills -->
<div
  v-if="
    selectedJob.match_breakdown.skills.unmatched &&
    selectedJob.match_breakdown.skills.unmatched.length > 0
  "
  class="mt-2"
>
  <small class="text-danger fw-bold d-block mb-2">
    ⚠ Skills to Improve
  </small>

  <span
    v-for="skill in selectedJob.match_breakdown.skills.unmatched"
    :key="`missing-${skill}`"
    class="badge bg-danger-subtle text-danger me-2 mb-2 px-3 py-2"
  >
    {{ skill }}
  </span>
</div>

    <div class="d-flex justify-content-between mb-2">
      <span>Role</span>
      <strong>
        {{ selectedJob.match_breakdown.role.score }}/20
      </strong>
    </div>

    <div class="d-flex justify-content-between mb-2">
      <span>Location</span>
      <strong>
        {{ selectedJob.match_breakdown.location.score }}/15
      </strong>
    </div>

    <div class="d-flex justify-content-between">
      <span>Experience</span>
      <strong>
        {{ selectedJob.match_breakdown.experience.score }}/15
      </strong>
    </div>

  </div>
</div>

        <!-- Match Information -->
        <div class="alert alert-info border-0">
          <strong>Why this job matches you</strong>
          <p class="mb-0 mt-1">
            This opportunity has been matched against your profile based on
            your skills, preferred role, and preferred location.
          </p>
        </div>

      </div>

      <!-- Modal Footer -->
      <div class="modal-footer">

        <button
          type="button"
          class="btn btn-outline-secondary"
          @click="closeJobDetails"
        >
          Close
        </button>

        <button
          type="button"
          class="btn"
          :class="
            isJobSaved(selectedJob.id)
              ? 'btn-success'
              : 'btn-outline-primary'
          "
          @click="handleSaveJob(selectedJob)"
        >
          {{
            isJobSaved(selectedJob.id)
              ? "✓ Saved"
              : "Save Job"
          }}
        </button>

        <button
          type="button"
          class="btn btn-outline-success"
          @click="handleMarkApplied(selectedJob)"
        >
          Mark as Applied
        </button>

        <a
          v-if="isSafeApplicationUrl(selectedJob.apply_url)"
          :href="selectedJob.apply_url"
          target="_blank"
          rel="noopener noreferrer"
          class="btn btn-primary"
        >
          Apply Now ↗
        </a>
        <span
          v-else
          class="btn btn-outline-secondary disabled"
          aria-disabled="true"
        >
          Application link unavailable
        </span>

      </div>

    </div>
  </div>
</div>


  </div>
</template>

<script setup>
import {
  ref,
  computed,
  onMounted,
  onUnmounted,
  watch,
  nextTick,
} from "vue";
const isAuthenticated = ref(false);
const isDemoMode = computed(() => !isAuthenticated.value);
const showLogin = ref(false);
const loginEmail = ref("");
const loginPassword = ref("");
const loginError = ref("");
const loginLoading = ref(false);
const isPhase6TestMode =
  import.meta.env.DEV &&
  new URLSearchParams(window.location.search).get("testJobs") === "1";

import Navbar from "./components/Navbar.vue";
import StatsCard from "./components/StatsCard.vue";
import JobCard from "./components/JobCard.vue";
import ProfileForm from "./components/ProfileForm.vue";
import {
  getFresherSuitability,
  parseExperienceRequirement,
  scoreExperienceMatch,
} from "./utils/jobIndicators.js";
import { calculateMatchScore } from "./utils/matchScoring.js";
import {
  getReminderCounts,
  getReminderStatus,
} from "./utils/reminderStatus.js";
import { createLocalDateRefresh } from "./utils/localDateRefresh.js";
import { sameJobId } from "./utils/jobIdentity.js";
import { loadDashboardData } from "./utils/dashboardData.js";
import { getJobProviderFeedback } from "./utils/jobProviderStatus.js";
import {
  getSavedJobIds,
  removeSavedJob,
  upsertSavedJob,
} from "./utils/savedJobState.js";
import {
  matchesJobTypeFilter,
  matchesRemoteOnlyFilter,
} from "./utils/jobFilters.js";
import { matchesJobAgeFilter } from "./utils/jobAgeFilter.js";
import { isSafeApplicationUrl } from "./utils/safeApplicationUrl.js";

import {
  getAuthSession,
  getDemoApplications,
  getDemoProfile,
  getDemoSavedJobs,
  getJobs,
  getProfile,
  saveJob,
  getSavedJobs,
  deleteSavedJob,
  getApplications,
  createApplication,
  updateApplication,
  deleteApplication,
  login,
  logout,
  setCsrfToken,
} from "./services/api";
import { getMatchedSavedJobs } from "./utils/savedJobScoring.js";
import {
  getRecommendationSuitability,
} from "./utils/recommendationSuitability.js";


const activePage = ref("dashboard");
const localDate = ref(new Date());
const localDateRefresh = createLocalDateRefresh((currentDate) => {
  localDate.value = currentDate;
});

const jobs = ref([]);
const profile = ref(null);
const keyword = ref("");
const location = ref("");
const jobType = ref("");
const remoteOnly = ref(false);
const sortBy = ref("match");
const minMatch = ref(0);
const jobAge = ref(isPhase6TestMode ? "7" : "1");
const currentPage = ref(1);
const jobsPerPage = ref(5);
const loading = ref(false);
const error = ref("");
const profileError = ref("");
const jobProviderFeedback = ref(null);
const savedJobs = ref([]);
const savedJobIds = ref([]);
const selectedJob = ref(null);
const showJobDetails = ref(false);
const applications = ref([]);
const totalApplications = computed(() => applications.value.length);

const totalInterviews = computed(
  () =>
    applications.value.filter((app) => app.status === "Interview").length
);

const totalOffers = computed(
  () =>
    applications.value.filter((app) => app.status === "Offer").length
);

const totalSavedJobs = computed(() => savedJobs.value.length);
const applicationsLoading = ref(false);
const applicationsError = ref("");
const savedJobsLoading = ref(false);
const savedJobsError = ref("");


async function loadJobs() {
  if (searchDebounceTimer) {
    clearTimeout(searchDebounceTimer);
    searchDebounceTimer = null;
  }

  const requestKey = getJobSearchKey();

  if (loading.value) {
    pendingSearchKey =
      requestKey === activeSearchKey ? null : requestKey;
    return;
  }

  activeSearchKey = requestKey;
  loading.value = true;
  error.value = "";
  jobProviderFeedback.value = null;

  try {
    const dashboardData = await loadDashboardData(
      () => {
        if (isPhase6TestMode) {
          return import("./dev/phase6Jobs.json").then(
            (module) => module.default,
          );
        }
        return getJobs(
          keyword.value.trim(),
          location.value.trim() || "Bengaluru",
          Number(jobAge.value),
            );
      },
      () => isDemoMode.value ? getDemoProfile() : getProfile(),
    );
    const jobsResponse = dashboardData.jobs;

    const providerFeedback = isPhase6TestMode
  ? null
  : getJobProviderFeedback(jobsResponse);

if (providerFeedback?.kind === "error") {
  error.value = providerFeedback.message;
}

jobProviderFeedback.value = providerFeedback;

    jobs.value = Array.isArray(jobsResponse)
      ? jobsResponse
      : Array.isArray(jobsResponse?.jobs)
        ? jobsResponse.jobs
        : [];

    profile.value = dashboardData.profile;
    profileError.value = dashboardData.profileError
      ? "Your profile could not be loaded. Jobs are shown without personalized match scores."
      : dashboardData.profile
        ? ""
        : "No profile is available. Jobs are shown without personalized match scores.";

    if (dashboardData.profileError) {
      console.error("Error loading profile:", dashboardData.profileError);
    }
  } catch (err) {
    console.error("Error loading jobs:", err);

    error.value =
      "Unable to load jobs. Please check that your backend is running.";
  } finally {
    loading.value = false;
    activeSearchKey = null;

    const shouldLoadPendingSearch =
      pendingSearchKey !== null &&
      pendingSearchKey === getJobSearchKey();
    pendingSearchKey = null;

    if (shouldLoadPendingSearch) {
      void loadJobs();
    }
  }
}

let searchDebounceTimer = null;
let activeSearchKey = null;
let pendingSearchKey = null;

function getJobSearchKey() {
  return JSON.stringify([
    keyword.value.trim(),
    location.value.trim() || "Bengaluru",
    Number(jobAge.value),
  ]);
}

function scheduleJobSearch() {
  if (searchDebounceTimer) {
    clearTimeout(searchDebounceTimer);
  }

  searchDebounceTimer = setTimeout(() => {
    searchDebounceTimer = null;
    loadJobs();
  }, 600);
}

async function handleSaveJob(job) {
  if (isPhase6TestMode) {
  alert("Saving is disabled in Phase 6 test mode.");
  return;
}
  if (isDemoMode.value) {
    alert("Saving jobs is disabled in this public demo.");
    return;
  }
  try {
    if (isJobSaved(job.id)) {
      return;
    }

    const response = await saveJob({
      job_id: job.id,
      title: job.title,
      company: job.company,
      location: job.location,
      job_type: job.job_type,
      skills: job.skills,
      match_score: job.match_score,
    });

    if (!response?.job) {
      throw new Error("Save response did not include the saved job");
    }

    savedJobs.value = upsertSavedJob(savedJobs.value, response.job);
    savedJobIds.value = getSavedJobIds(savedJobs.value);

    alert(response.message);
  } catch (err) {
    console.error("Error saving job:", err);

    alert(
      err.response?.data?.message ||
      "Unable to save this job. Please try again."
    );
  }
}

async function loadSavedJobs() {
  savedJobsLoading.value = true;
  savedJobsError.value = "";

  try {
    const data = isDemoMode.value
      ? await getDemoSavedJobs()
      : await getSavedJobs();

    savedJobs.value = Array.isArray(data)
      ? data
      : data.saved_jobs || [];

    savedJobIds.value = getSavedJobIds(savedJobs.value);
  } catch (err) {
    console.error("Error loading saved jobs:", err);
    savedJobsError.value = "Unable to load saved jobs. Please try again.";
  } finally {
    savedJobsLoading.value = false;
  }
}

async function handleDeleteSavedJob(savedJobId) {
  if (isDemoMode.value) {
    alert("Deleting saved jobs is disabled in this public demo.");
    return;
  }
  const confirmed = window.confirm(
    "Are you sure you want to remove this saved job?"
  );

  if (!confirmed) return;

  try {
    await deleteSavedJob(savedJobId);
    savedJobs.value = removeSavedJob(savedJobs.value, savedJobId);
    savedJobIds.value = getSavedJobIds(savedJobs.value);
  } catch (err) {
    console.error("Error deleting saved job:", err);
    alert("Unable to remove this job. Please try again.");
  }
}

async function handleMarkApplied(job) {
  if (isPhase6TestMode) {
  alert("Application tracking is disabled in Phase 6 test mode.");
  return;
}
  if (isDemoMode.value) {
    alert("Application tracking is disabled in this public demo.");
    return;
  }
  try {
    const jobId = job.job_id ?? job.id;

    // Prevent duplicate applications
    const alreadyApplied = applications.value.some(
      (app) => sameJobId(app.job_id, jobId)
    );

    if (alreadyApplied) {
      alert("You have already added this job to your applications.");
      return;
    }

    await createApplication({
      job_id: jobId,
      title: job.title,
      company: job.company,
      location: job.location,
      job_type: job.job_type,
      apply_url: job.apply_url || "",
      notes: "",
    });

    await loadApplications();

    alert("Job added to My Applications successfully!");

    closeJobDetails();
  } catch (error) {
    console.error("Error adding application:", error);
    alert("Failed to add this job to My Applications.");
  }
}

async function loadApplications() {
  applicationsLoading.value = true;
  applicationsError.value = "";

  try {
    const data = isDemoMode.value
      ? await getDemoApplications()
      : await getApplications();

    applications.value = Array.isArray(data)
      ? data
      : data.applications || [];
  } catch (err) {
    console.error("Error loading applications:", err);
    applicationsError.value = "Unable to load applications.";
  } finally {
    applicationsLoading.value = false;
  }
}

async function handleUpdateApplication(applicationId, status) {
  if (isDemoMode.value) {
    alert("Updating application status is disabled in this public demo.");
    return;
  }
  try {
    const response = await updateApplication(applicationId, { status });

    const updatedApplication = response.application;

    applications.value = applications.value.map((application) =>
      application.id === applicationId
        ? updatedApplication
        : application
    );
  } catch (err) {
    console.error("Error updating application:", err);
    alert("Unable to update application status.");
  }
}

async function handleSaveNotes(application) {
  if (isDemoMode.value) {
    alert("Editing application notes is disabled in this public demo.");
    return;
  }
  try {
    await updateApplication(application.id, {
      notes: application.notes || "",
    });

    alert("Application notes saved successfully!");
  } catch (error) {
    console.error("Error saving application notes:", error);
    alert("Failed to save application notes.");
  }
}

async function handleSaveFollowUp(application) {
  if (isDemoMode.value) {
    alert("Editing follow-up reminders is disabled in this public demo.");
    return;
  }
  try {
    await updateApplication(application.id, {
      follow_up_date: application.follow_up_date || null,
    });

    alert("Follow-up reminder saved successfully!");
  } catch (error) {
    console.error("Error saving follow-up reminder:", error);
    alert("Failed to save follow-up reminder.");
  }
}

async function handleDeleteApplication(applicationId) {
  if (isDemoMode.value) {
    alert("Deleting applications is disabled in this public demo.");
    return;
  }
  const confirmed = window.confirm(
    "Are you sure you want to delete this application?"
  );

  if (!confirmed) return;

  try {
    await deleteApplication(applicationId);

    applications.value = applications.value.filter(
      (application) => application.id !== applicationId
    );
  } catch (err) {
    console.error("Error deleting application:", err);
    alert("Unable to delete this application.");
  }
}


function getApplicationStatus(jobId) {
  const application = applications.value.find(
    (app) => sameJobId(app.job_id, jobId)
  );

  return application?.status || "";
}

function isJobSaved(jobId) {
  return savedJobIds.value.some((savedJobId) =>
    sameJobId(savedJobId, jobId)
  );
}


function normalize(value) {
  return String(value || "")
    .toLowerCase()
    .replace(/["']/g, "")
    .trim();
}

function normalizeLocation(value) {
  return normalize(value)
    .replace(/\bbangalore\b/g, "bengaluru");
}

function isRemoteIndiaLocation(value) {
  const normalized = normalize(value);
  const indiaExcluded =
    /\b(?:not|excluding|except|outside)\s+(?:in\s+)?india\b/.test(
      normalized
    ) ||
    /\bindia\s+(?:is\s+)?(?:not eligible|excluded|unavailable)\b/.test(
      normalized
    );

  return (
    /\bremote\b/.test(normalized) &&
    /\bindia\b/.test(normalized) &&
    !indiaExcluded
  );
}





function getJobPriority(job) {
  const score = job.match_score || 0;

  const experienceScore =
    job.match_breakdown?.experience?.score || 0;

  const jobExperience = parseExperienceRequirement(job.experience);

  const hasExperienceMismatch =
    Boolean(profile.value?.experience_level) &&
    jobExperience.type !== "unknown" &&
    experienceScore === 0;

  const jobAgeDays = job.created
    ? (new Date() - new Date(job.created)) /
      (1000 * 60 * 60 * 24)
    : null;

  const isFresh =
    jobAgeDays !== null &&
    jobAgeDays >= 0 &&
    jobAgeDays <= 1;

  const isRecent =
    jobAgeDays !== null &&
    jobAgeDays <= 7;

  // High Priority
  if (
    score >= 70 &&
    isFresh &&
    !hasExperienceMismatch
  ) {
    return {
      level: "high",
      label: "High Priority",
    };
  }

  // Medium Priority
  if (
    score >= 55 &&
    isRecent &&
    !hasExperienceMismatch
  ) {
    return {
      level: "medium",
      label: "Medium Priority",
    };
  }

  // Low Priority
  return {
    level: "low",
    label: "Low Priority",
  };
}

function getExperienceWarning(job) {
  if (!job?.experience) {
    return "";
  }

  const profileExperience = profile.value?.experience_level;
  const jobRequirement = parseExperienceRequirement(job.experience);

  if (
    !profileExperience ||
    jobRequirement.type === "unknown" ||
    scoreExperienceMatch(profile.value, job) > 0
  ) {
    return "";
  }

  return `This job requires ${job.experience} of experience, while your profile is set to ${profileExperience}.`;
}

const matchedJobs = computed(() => {
  return jobs.value.map((job) => {
    const match = calculateMatchScore(
      job,
      profile.value
    );

    const jobWithMatch = {
      ...job,
      match_score: match.score,
      match_breakdown: match.breakdown,
    };

    const priority = getJobPriority(jobWithMatch);
    const suitability = getFresherSuitability(jobWithMatch);

    const recommendationSuitability =
      getRecommendationSuitability(
        jobWithMatch,
        profile.value,
        match.breakdown
      );

    return {
      ...jobWithMatch,
      priority: priority.level,
      priority_label: priority.label,

      // Existing fresher suitability remains unchanged.
      suitability: suitability.level,
      suitability_label: suitability.label,

      // New, separate recommendation assessment.
      recommendation_suitability: recommendationSuitability.level,
      recommendation_suitability_label: recommendationSuitability.label,
    };
  });
});

const matchedSavedJobs = computed(() =>
  getMatchedSavedJobs(
    savedJobs.value,
    jobs.value,
    profile.value,
  )
);

const filteredJobs = computed(() => {
  return (matchedJobs.value || []).filter((job) => {
    const searchText = keyword.value.toLowerCase().trim();
    const searchLocation = normalizeLocation(location.value);
    const selectedJobType = jobType.value.toLowerCase().trim();

    const matchesKeyword =
      !searchText ||
      job.title?.toLowerCase().includes(searchText) ||
      job.company?.toLowerCase().includes(searchText) ||
      job.skills?.some((skill) =>
        skill.toLowerCase().includes(searchText)
      );

    const matchesLocation =
      !searchLocation ||
      normalizeLocation(job.location).includes(searchLocation) ||
      isRemoteIndiaLocation(job.location);

    const matchesJobType = matchesJobTypeFilter(
      job,
      selectedJobType,
    );

    const matchesRemote =
       !remoteOnly.value ||
       matchesRemoteOnlyFilter(job);

    const matchesMinMatch =
       job.match_score >= minMatch.value;

    const matchesJobAge = matchesJobAgeFilter(
      job.created,
      jobAge.value
    );

    return matchesKeyword && matchesLocation && matchesJobType && matchesMinMatch && matchesRemote && matchesJobAge;
  });
});

watch(
  [keyword, location, jobType, minMatch, remoteOnly, sortBy , jobAge],
  () => {
    currentPage.value = 1;
  }
);


watch(jobAge, () => {
  loadJobs();
});

const sortedJobs = computed(() => {

  const jobsList = [...filteredJobs.value];

  if (sortBy.value === "match") {

    return jobsList.sort(
      (a, b) => b.match_score - a.match_score
    );

  }

  if (sortBy.value === "match-low") {

    return jobsList.sort(
      (a, b) => a.match_score - b.match_score
    );

  }

  if (sortBy.value === "title") {

    return jobsList.sort((a, b) =>
      a.title.localeCompare(b.title)
    );

  }

  if (sortBy.value === "newest") {

    return jobsList.sort((a, b) => {
      const dateA = new Date(a.created || 0);
      const dateB = new Date(b.created || 0);

      return dateB - dateA;
    });

  }

  return jobsList;

});

const totalPages = computed(() => {
  return Math.ceil(sortedJobs.value.length / jobsPerPage.value);
});

const paginatedJobs = computed(() => {
  const start = (currentPage.value - 1) * jobsPerPage.value;
  const end = start + jobsPerPage.value;

  return sortedJobs.value.slice(start, end);
});

function nextPage() {
  if (currentPage.value < totalPages.value) {
    currentPage.value++;
  }
}

function previousPage() {
  if (currentPage.value > 1) {
    currentPage.value--;
  }
}

function handleProfileSaved(updatedProfile) {
  profile.value = updatedProfile;
  currentPage.value = 1;
}

async function handleNavigate(page) {
  if (page === "find-jobs") {
    activePage.value = "dashboard";
    await nextTick();
    document.getElementById("job-search-section")?.scrollIntoView({
      behavior: "smooth",
      block: "start",
    });
    return;
  }

  activePage.value = page;

  if (page === "saved-jobs") {
    loadSavedJobs();
  }

  if (page === "applications") {
    loadApplications();
  }
}

const reminderCounts = computed(() =>
  getReminderCounts(applications.value, localDate.value)
);
const overdueReminders = computed(() => reminderCounts.value.overdue);
const remindersDueToday = computed(() => reminderCounts.value.dueToday);
const upcomingReminders = computed(() => reminderCounts.value.upcoming);

const applicationStatusCounts = computed(() => {
  const statuses = [
    "Applied",
    "Assessment",
    "Interview",
    "Offer",
    "Rejected",
  ];

  return statuses.map((status) => ({
    status,
    count: applications.value.filter(
      (app) => app.status === status
    ).length,
  }));
});


function handleViewDetails(job) {
  selectedJob.value = job;
  showJobDetails.value = true;
}

function closeJobDetails() {
  showJobDetails.value = false;
  selectedJob.value = null;
}

async function initializeAuthentication() {
  try {
    const result = await getAuthSession();
    isAuthenticated.value = result.authenticated === true;
  } catch (error) {
    setCsrfToken("");
    isAuthenticated.value = false;
    console.error("Unable to restore the private session:", error);
  }

  await Promise.all([
    loadJobs(),
    loadSavedJobs(),
    loadApplications(),
  ]);
}

async function handleLogin() {
  loginLoading.value = true;
  loginError.value = "";

  try {
    await login(loginEmail.value, loginPassword.value);
    isAuthenticated.value = true;
    showLogin.value = false;
    loginPassword.value = "";
    await Promise.all([
      loadJobs(),
      loadSavedJobs(),
      loadApplications(),
    ]);
  } catch (error) {
    loginError.value = error.response?.status === 429
      ? "Too many sign-in attempts. Please wait and try again."
      : "Unable to sign in with those credentials.";
  } finally {
    loginLoading.value = false;
  }
}

async function handleLogout() {
  try {
    await logout();
    isAuthenticated.value = false;
    activePage.value = "dashboard";
    profile.value = null;
    savedJobs.value = [];
    savedJobIds.value = [];
    applications.value = [];
    await Promise.all([
      loadJobs(),
      loadSavedJobs(),
      loadApplications(),
    ]);
  } catch (error) {
    console.error("Unable to end the private session:", error);
    alert("Unable to sign out. Please try again.");
  }
}

onMounted(() => {
  localDateRefresh.start();
  initializeAuthentication();
});

onUnmounted(() => {
  localDateRefresh.stop();
});
</script>