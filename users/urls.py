
from django.urls import path
from django.http import JsonResponse
from django.views.decorators.csrf import csrf_exempt
from .views import IssueListCreateAPIView, IssueDetailAPIView

from .views import (
    UserListCreateAPIView,
    UserDetailAPIView,
    UserProfileDetailAPIView,
    AvailableTeamLeadersAPIView,
    ClientListCreateAPIView,
    ClientDetailAPIView,
    ProjectListCreateAPIView,
    ProjectDetailAPIView,
    ProjectPercentageAPIView,
    LoginAPIView,
    SendOTPAPIView,
    VerifyOTPAPIView,
    ForgotPasswordAPIView,
    ResetPasswordAPIView,
    ProfileListAPIView,
    ProfileDetailAPIView,
    ProfileUsersAPIView,
    UserRestoreAPIView,
    ClientRestoreAPIView,
    ProjectRestoreAPIView,
    ProjectTaskListCreateAPIView,
    ProjectTaskDetailAPIView,
    TaskCommentListCreateAPIView,
    ProjectTypeListCreateAPIView,
    ProjectTypeDetailAPIView,
    ProjectStatusListCreateAPIView,
    ProjectStatusDetailAPIView,
    TaskStatusListCreateAPIView,
    TaskStatusDetailAPIView,
    ProjectMappingListCreateAPIView,
    ProjectSubTaskListCreateAPIView,
    CommonMassAPIView,
    ProfilePermissionAPIView,
    MetadataAPIView
    
)


@csrf_exempt
def invalid_api_url(request, invalid_path=''):
    return JsonResponse(
        {
            "error": "Invalid API URL.",
            "message": "The requested API endpoint does not exist."
        },
        status=404
    )


urlpatterns = [

    # User CRUD APIs
    path(
        'users/',
        UserListCreateAPIView.as_view(),
        name='user-list-create'
    ),

    # Available Team Leaders API
    path(
        'available-team-leaders/',
        AvailableTeamLeadersAPIView.as_view(),
        name='available-team-leaders'
    ),

    # User Restore APIs
    path(
        'users/restore/',
        UserRestoreAPIView.as_view(),
        name='user-restore'
    ),
    path(
        'users/<int:pk>/restore/',
        UserRestoreAPIView.as_view(),
        name='user-restore-detail'
    ),

    # User Detail APIs
    path(
        'users/<int:pk>/profile/',
        UserProfileDetailAPIView.as_view(),
        name='user-profile-detail'
    ),
    path(
        'users/<int:pk>/',
        UserDetailAPIView.as_view(),
        name='user-detail'
    ),

    # Authentication APIs
    path('auth/login/', LoginAPIView.as_view(), name='login'),
    path('auth/send-otp/', SendOTPAPIView.as_view(), name='send-otp'),
    path('auth/verify-otp/', VerifyOTPAPIView.as_view(), name='verify-otp'),
    path(
        'auth/forgot-password/',
        ForgotPasswordAPIView.as_view(),
        name='forgot-password'
    ),
    path(
        'auth/reset-password/',
        ResetPasswordAPIView.as_view(),
        name='reset-password'
    ),

    # Project Restore API
    path(
        'projects/restore/',
        ProjectRestoreAPIView.as_view(),
        name='project-restore'
    ),

    # Project CRUD APIs
    path(
        'projects/',
        ProjectListCreateAPIView.as_view(),
        name='project-list-create'
    ),
    path(
        'projects/<int:pk>/',
        ProjectDetailAPIView.as_view(),
        name='project-detail'
    ),

    # Project Percentage API
    path(
        'project-percentage/',
        ProjectPercentageAPIView.as_view(),
        name='project-percentage'
    ),
    path(
        'project-percentage/<int:project_id>/',
        ProjectPercentageAPIView.as_view(),
        name='project-percentage-detail'
    ),

    # Project Mapping APIs
    path(
        'project-mappings/',
        ProjectMappingListCreateAPIView.as_view(),
        name='project-mapping-list-create'
    ),
    path(
        'project-mappings/<int:pk>/',
        ProjectMappingListCreateAPIView.as_view(),
        name='project-mapping-detail'
    ),

    # Project Task APIs
    path(
        'projects/tasks/',
        ProjectTaskListCreateAPIView.as_view(),
        name='project-task-list-create'
    ),
    path(
        'projects/tasks/<int:pk>/',
        ProjectTaskDetailAPIView.as_view(),
        name='project-task-detail'
    ),

    # Project SubTask APIs
    path(
        'project-subtasks/',
        ProjectSubTaskListCreateAPIView.as_view(),
        name='project-subtasks'
    ),
    path(
        'project-subtasks/<int:pk>/',
        ProjectSubTaskListCreateAPIView.as_view(),
        name='project-subtask-detail'
    ),

    # Task Comment APIs
    path(
        'task-comments/',
        TaskCommentListCreateAPIView.as_view(),
        name='task-comment-list-create'
    ),

    # Profile CRUD APIs
    path(
        'profiles/',
        ProfileListAPIView.as_view(),
        name='profile-list'
    ),

    # Profile Permission Management API
    path(
        'profile-permissions/',
        ProfilePermissionAPIView.as_view(),
        name='profile-permissions'
    ),
    path(
        'profiles/<int:pk>/',
        ProfileDetailAPIView.as_view(),
        name='profile-detail'
    ),

    # Client Restore APIs
    path(
        'clients/restore/',
        ClientRestoreAPIView.as_view(),
        name='client-restore'
    ),
    path(
        'clients/<int:pk>/restore/',
        ClientRestoreAPIView.as_view(),
        name='client-restore-detail'
    ),

    # Client CRUD APIs
    path(
        'clients/',
        ClientListCreateAPIView.as_view(),
        name='client-list-create'
    ),
    path(
        'clients/<int:pk>/',
        ClientDetailAPIView.as_view(),
        name='client-detail'
    ),

    # Project Type CRUD APIs
    path(
        'project-types/',
        ProjectTypeListCreateAPIView.as_view(),
        name='project-type-list-create'
    ),
    path(
        'project-types/<int:pk>/',
        ProjectTypeDetailAPIView.as_view(),
        name='project-type-detail'
    ),

    # Project Status CRUD APIs
    path(
        'project-statuses/',
        ProjectStatusListCreateAPIView.as_view(),
        name='project-status-list-create'
    ),
    path(
        'project-statuses/<int:pk>/',
        ProjectStatusDetailAPIView.as_view(),
        name='project-status-detail'
    ),

    # Task Status CRUD APIs
    path(
        'task-statuses/',
        TaskStatusListCreateAPIView.as_view(),
        name='task-status-list-create'
    ),
    path(
        'task-statuses/<int:pk>/',
        TaskStatusDetailAPIView.as_view(),
        name='task-status-detail'
    ),

    # Common Bulk Update and Delete API
    path(
        'common-mass/',
        CommonMassAPIView.as_view(),
        name='common-mass'
    ),
    path('metadata/',
         MetadataAPIView.as_view(),
         name='metadata'),
    

    # Invalid Root URL
    path(
        '',
        invalid_api_url,
        name='invalid-root-url'
    ),

    path('issues/', IssueListCreateAPIView.as_view(), name='issue-list-create'),
    path('issues/<int:pk>/', IssueDetailAPIView.as_view(), name='issue-detail'),

    # Invalid API URL - Catch All Methods
    path(
        '<path:invalid_path>',
        invalid_api_url,
        name='invalid-api-url'
    ),


    
]
