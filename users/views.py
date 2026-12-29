from datetime import timedelta
import secrets
import json
from django.db.models import Q

from .models import Issue
from .serializers import IssueSerializer
from django.core.mail import send_mail
from django.utils import timezone
from django.db import transaction
from django.shortcuts import get_object_or_404
from .models import ProjectAttachment
from rest_framework.exceptions import MethodNotAllowed

from django.db.models import (Count,Q,OuterRef,Subquery,IntegerField,Value)
from django.db.models.functions import Coalesce
from django.utils.dateparse import parse_date
from django.contrib.auth.models import Permission

from rest_framework import status, serializers
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.pagination import PageNumberPagination
from rest_framework_simplejwt.authentication import JWTAuthentication
from rest_framework.renderers import JSONRenderer
from rest_framework.parsers import JSONParser, MultiPartParser, FormParser
from django.db.models.deletion import ProtectedError
from rest_framework.exceptions import ValidationError

from .models import (
    User, Client, Project, Profile,
    ProjectTask, TaskComment, get_default_profile,
    ProjectType, ProjectStatus, TaskStatus,
    ProjectMapping,   ProjectSubTask, Issue,
)


from .serializers import (
    UserListQuerySerializer,
    ClientListQuerySerializer,
    LoginSerializer,
    SendOTPSerializer,
    UserSerializer,
    UserCreateSerializer,
    UserUpdateSerializer,
    VerifyOTPSerializer,
    ResetPasswordSerializer,
    ClientSerializer,
    ProjectSerializer,
    ProfileCRUDSerializer,
    ProjectTaskSerializer,
    TaskCommentSerializer,
    ProjectListQuerySerializer,
    ProfileRoleQuerySerializer,
    ProfileDetailActionSerializer,
    ProfileUsersQuerySerializer,
    RestoreIDsSerializer,
    ProjectTaskListQuerySerializer,
    TaskCommentListQuerySerializer,
    UserClientSerializer,
    ProjectTypeCRUDSerializer,
    ProjectStatusCRUDSerializer,
    TaskStatusCRUDSerializer,
    ProjectMappingSerializer,
    ProjectAttachment,
    ProjectAttachmentSerializer,
    ProjectPercentageSerializer,
    ProjectSubTaskSerializer,
    ProjectUserSerializer,
    ProfilePermissionSerializer,
     IssueSerializer,
)

# 1 Pagination Configuration
class ClientPagination(PageNumberPagination):
    page_size = 150
    page_size_query_param = 'page_size'
    max_page_size = 100

# 2. User List, Search, Filters, Pagination and Create API
class UserListCreateAPIView(APIView):
    renderer_classes = [JSONRenderer]
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]
    serializer_class = UserCreateSerializer

    def is_super_admin(self, request):
        profile = getattr(request.user, 'profile', None)
        return bool(
            profile and profile.name.strip().lower() == 'super admin'
        )

    def has_dynamic_user_permission(self, request, codename):
        profile = getattr(request.user, 'profile', None)

        if not profile:
            return False

        if self.is_super_admin(request):
            return True

        return profile.permissions.filter(
            codename=codename,
            content_type__app_label='users'
        ).exists()

    def can_view_all_users(self, request):
        profile = getattr(request.user, 'profile', None)

        if not profile:
            return False

        return profile.name.strip().lower() in [
            'super admin',
            'admin'
        ]

    def parse_request_data(self, request):
        data = {
            key: request.data.get(key)
            for key in request.data
        }

        for field in ['communications', 'addresses']:
            value = data.get(field)

            if isinstance(value, str):
                try:
                    parsed_value = json.loads(value)

                    if not isinstance(parsed_value, list):
                        raise ValueError

                    data[field] = parsed_value

                except (json.JSONDecodeError, ValueError):
                    raise ValidationError({
                        field: f'{field} must be a valid JSON array.'
                    })

        return data

    def get(self, request):

        if not self.has_dynamic_user_permission(request, 'view_user'):
            return Response(
                {'error': 'You do not have permission to view users.'},
                status=status.HTTP_403_FORBIDDEN
            )

        is_admin = self.can_view_all_users(request)

        query_serializer = UserListQuerySerializer(
            data=request.query_params
        )

        if not query_serializer.is_valid():
            error = next(iter(query_serializer.errors.values()))[0]
            return Response(
                {'error': str(error)},
                status=status.HTTP_400_BAD_REQUEST
            )

        validated_filters = query_serializer.validated_data

        user_status = validated_filters.get('status', 'Active')
        date_from = validated_filters.get('date_from', '')
        date_to = validated_filters.get('date_to', '')
        profile = validated_filters.get('profile', '').strip()
        profile_id = validated_filters.get('profile_id')

        search = validated_filters.get('search', '')
        gender = validated_filters.get('gender', '')
        blood_group = validated_filters.get('blood_group', '')
        nationality = validated_filters.get('nationality', '')

        if is_admin:

            if profile:
                is_client = profile.lower() == 'client'

                base_users = User.objects.filter(
                    profile__name__iexact=profile
                )

            elif profile_id is not None:
                is_client = Profile.objects.filter(
                    id=profile_id,
                    name__iexact='client'
                ).exists()

                base_users = User.objects.filter(
                    profile_id=profile_id
                )

            else:
                base_users = User.objects.exclude(
                    profile__name__iexact='client'
                )
                is_client = False

        else:
            base_users = User.objects.filter(
                Q(pk=request.user.pk) |
                Q(created_by=request.user)
            ).distinct()

            user_profile = getattr(request.user, 'profile', None)

            is_client = (
                user_profile and
                user_profile.name.strip().lower() == 'client'
            )

            if profile:
                base_users = base_users.filter(
                    profile__name__iexact=profile
                )

            if profile_id is not None:
                base_users = base_users.filter(
                    profile_id=profile_id
                )

        total_count = base_users.count()

        active_count = base_users.filter(
            status__iexact='Active'
        ).count()

        inactive_count = base_users.filter(
            status__iexact='Inactive'
        ).count()

        users = base_users.filter(
            status__iexact=user_status
        ).order_by('id')

        # Search Filter
        if search:
            users = users.filter(
                Q(first_name__icontains=search) |
                Q(last_name__icontains=search) |
                Q(email__icontains=search) |
                Q(profile__name__icontains=search) |
                Q(communications__email__icontains=search) |
                Q(communications__phone__icontains=search)
            ).distinct()

        # Gender Filter
        if gender:
            users = users.filter(
                gender__iexact=gender
            )

        # Blood Group Filter
        if blood_group:
            users = users.filter(
                blood_group__iexact=blood_group
            )

        # Nationality Filter
        if nationality:
            users = users.filter(
                addresses__nationality__icontains=nationality
            ).distinct()

        # Date of Birth Range Filter
        if date_from:
            users = users.filter(
                date_of_birth__gte=parse_date(date_from)
            )

        if date_to:
            users = users.filter(
                date_of_birth__lte=parse_date(date_to)
            )

        # Check Empty Filter Results
        filter_params = [
            'status',
            'date_from',
            'date_to',
            'profile',
            'profile_id',
            'search',
            'gender',
            'blood_group',
            'nationality'
        ]

        has_filters = any(
            validated_filters.get(param, '')
            for param in filter_params
        )

        if has_filters and not users.exists():
            return Response(
                {
                    'message': 'No users found matching the applied filters.'
                },
                status=status.HTTP_200_OK
            )

        # Pagination
        paginator = ClientPagination()
        paginated_users = paginator.paginate_queryset(users, request)

        serializer_class = (
            UserClientSerializer if is_client else UserSerializer
        )

        serializer = serializer_class(
            paginated_users,
            many=True,
            context={'request': request}
        )

        response = paginator.get_paginated_response(serializer.data)

        if is_client:
            response.data.update({
                'total_clients': total_count,
                'active_clients': active_count,
                'inactive_clients': inactive_count
            })
        else:
            response.data.update({
                'total_users': total_count,
                'active_users': active_count,
                'inactive_users': inactive_count
            })

        return response

    def post(self, request):

        if not self.has_dynamic_user_permission(request, 'add_user'):
            return Response(
                {'error': 'You do not have permission to create users.'},
                status=status.HTTP_403_FORBIDDEN
            )

        try:
            request_data = self.parse_request_data(request)
        except ValidationError as exc:
            return Response(
                {'error': exc.detail},
                status=status.HTTP_400_BAD_REQUEST
            )

        serializer = UserCreateSerializer(
            data=request_data,
            context={'request': request}
        )

        serializer.is_valid(raise_exception=True)

        profile = serializer.validated_data.get('profile')
        user_profile = getattr(request.user, 'profile', None)

        if (
            user_profile and
            user_profile.name.strip().lower() == 'admin' and
            profile and
            profile.name.strip().lower() == 'super admin'
        ):
            return Response(
                {'error': 'You do not have permission.'},
                status=status.HTTP_403_FORBIDDEN
            )

        user = serializer.save(
            created_by=request.user,
            modified_by=None
        )

        response_serializer = UserSerializer(
            user,
            context={'request': request}
        )

        response_data = response_serializer.data.copy()
        response_data.pop('updated_at', None)

        return Response(
            response_data,
            status=status.HTTP_201_CREATED
        )

#3 Available Team Leaders List API
class AvailableTeamLeadersAPIView(APIView):
    renderer_classes = [JSONRenderer]
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def get(self, request):

        user = request.user
        profile = getattr(user, 'profile', None)
        role = profile.name if profile else ''

        # Dynamic permission check
        if not profile or not profile.permissions.filter(
            codename='view_user',
            content_type__app_label='users'
        ).exists():
            return Response(
                {
                    'error': 'You do not have permission to view available team members.'
                },
                status=status.HTTP_403_FORBIDDEN
            )

        requested_role = request.query_params.get('role', '').strip()

        if requested_role not in ['Team Leader', 'Developer']:
            return Response(
                {
                    'error': 'Please provide a valid role: Team Leader or Developer.'
                },
                status=status.HTTP_400_BAD_REQUEST
            )

        if role == 'Team Leader':
            if requested_role != 'Developer':
                return Response(
                    {
                        'error': 'Team Leaders can access only the Developers list.'
                    },
                    status=status.HTTP_403_FORBIDDEN
                )

        elif role not in ['Super Admin', 'Admin', 'Manager']:
            return Response(
                {
                    'error': 'You do not have permission.'
                },
                status=status.HTTP_403_FORBIDDEN
            )

        available_users = User.objects.filter(
            profile__name__iexact=requested_role,
            status__iexact='Active'
        )

        if role == 'Admin':
            available_users = available_users.exclude(
                Q(created_by__profile__name__iexact='Super Admin')
            )

        available_users = available_users.order_by('id')

        if role == 'Manager' and requested_role == 'Team Leader':
            results = [
                {
                    'id': available_user.id,
                    'username': available_user.username,
                    'first_name': available_user.first_name,
                    'last_name': available_user.last_name,
                    'email': available_user.email,
                    'profiles': {
                        'id': available_user.profile.id,
                        'role': available_user.profile.profile_data.get(
                            'role', available_user.profile.name
                        ),
                        'is_active': available_user.profile.profile_data.get(
                            'is_active',
                            available_user.profile.status == 'Active'
                        ),
                        'is_default': available_user.profile.is_default
                    } if available_user.profile else None
                }
                for available_user in available_users
            ]

        elif role == 'Team Leader' and requested_role == 'Developer':
            results = [
                {
                    'id': available_user.id,
                    'username': available_user.username,
                    'first_name': available_user.first_name,
                    'last_name': available_user.last_name,
                    'email': available_user.email,
                    'profiles': {
                        'id': available_user.profile.id,
                        'role': available_user.profile.profile_data.get(
                            'role', available_user.profile.name
                        ),
                        'is_active': available_user.profile.profile_data.get(
                            'is_active',
                            available_user.profile.status == 'Active'
                        ),
                        'is_default': available_user.profile.is_default
                    } if available_user.profile else None
                }
                for available_user in available_users
            ]

        else:
            serializer = UserSerializer(
                available_users,
                many=True,
                context={'request': request}
            )
            results = serializer.data

        return Response(
            {
                'count': available_users.count(),
                'results': results
            },
            status=status.HTTP_200_OK
        )

# 4. User Retrieve, Update, Partial Update and Soft Delete API
class UserDetailAPIView(APIView):
    renderer_classes = [JSONRenderer]
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]
    serializer_class = UserUpdateSerializer

    def is_super_admin(self, request):
        profile = getattr(request.user, 'profile', None)
        return bool(
            profile and profile.name.strip().lower() == 'super admin'
        )

    def is_admin(self, request):
        profile = getattr(request.user, 'profile', None)
        return bool(
            profile and profile.name.strip().lower() == 'admin'
        )

    def has_dynamic_user_permission(self, request, codename):
        profile = getattr(request.user, 'profile', None)

        if not profile:
            return False

        if self.is_super_admin(request):
            return True

        return profile.permissions.filter(
            codename=codename,
            content_type__app_label='users'
        ).exists()

    def is_restricted_role(self, request):
        profile = getattr(request.user, 'profile', None)

        return bool(
            profile and profile.name.strip().lower() in [
                'manager',
                'team leader',
                'developer'
            ]
        )
    
    def is_profile_or_email_change(self, data):
        if 'profiles' in data or 'profile' in data or 'email' in data:
            return True

        communications = data.get('communications', [])

        if isinstance(communications, list):
            for communication in communications:
                if (
                    isinstance(communication, dict)
                    and 'email' in communication
                ):
                    return True

        return False

    def parse_request_data(self, request):
        data = {
            key: request.data.get(key)
            for key in request.data
        }

        for field in ['communications', 'addresses']:
            value = data.get(field)

            if isinstance(value, str):
                try:
                    parsed_value = json.loads(value)

                    if not isinstance(parsed_value, list):
                        raise ValueError

                    data[field] = parsed_value

                except (json.JSONDecodeError, ValueError):
                    raise ValidationError({
                        field: f'{field} must be a valid JSON array.'
                    })

        return data

    def get_accessible_users(self, request, for_management=False):
        if self.is_super_admin(request):
            return User.objects.all()

        if self.is_admin(request) and not for_management:
            return User.objects.all()

        return User.objects.filter(
            created_by=request.user
        )

    def has_object_management_permission(self, request, user):
        if self.is_super_admin(request):
            return True

        return user.created_by_id == request.user.pk

    def is_client_user(self, user):
        profile = getattr(user, 'profile', None)

        if profile:
            return profile.name.strip().lower() == 'client'

        return getattr(user, 'is_client', False)

    def can_update_target(self, request, user):
        if self.is_super_admin(request):
            return True

        if self.is_admin(request):
            return user.created_by_id == request.user.pk

        return (
            user.pk == request.user.pk or
            user.created_by_id == request.user.pk
        )

    def can_delete_target(self, request, user):
        if self.is_super_admin(request):
            return True

        target_profile = getattr(user, 'profile', None)

        if (
            target_profile and
            target_profile.name.strip().lower() == 'super admin'
        ):
            return False

        if self.is_admin(request):
            return user.created_by_id == request.user.pk

        creator_profile = getattr(
            getattr(user, 'created_by', None),
            'profile',
            None
        )

        if creator_profile:
            creator_role = creator_profile.name.strip().lower()

            if creator_role in ['super admin', 'admin']:
                return False

        return user.created_by_id == request.user.pk

    # GET - Retrieve User
    def get(self, request, pk):

        if not self.has_dynamic_user_permission(request, 'view_user'):
            return Response(
                {'error': 'You do not have permission to view users.'},
                status=status.HTTP_403_FORBIDDEN
            )

        user = User.objects.filter(pk=pk).first()

        if not user:
            return Response(
                {
                    'success': False,
                    'message': 'No User matches the given query.',
                    'errors': {}
                },
                status=status.HTTP_404_NOT_FOUND
            )

        # Inactive users are not accessible.
        if user.status != 'Active':
            return Response(
                {
                    'success': False,
                    'message': 'No User matches the given query.',
                    'errors': {}
                },
                status=status.HTTP_404_NOT_FOUND
            )

        if not self.is_super_admin(request) and not self.is_admin(request):

            if (
                user.pk != request.user.pk and
                user.created_by_id != request.user.pk
            ):
                return Response(
                    {
                        'success': False,
                        'message': 'You do not have permission.',
                        'errors': {}
                    },
                    status=status.HTTP_403_FORBIDDEN
                )

        serializer_class = (
            UserClientSerializer if self.is_client_user(user)
            else UserSerializer
        )

        serializer = serializer_class(
            user,
            context={'request': request}
        )

        return Response(serializer.data)

    def put(self, request, pk):

        if 'action' in request.data:
            action_serializer = UserUpdateSerializer(
                data={'action': request.data.get('action')},
                partial=True,
                context={'request': request}
            )

            if not action_serializer.is_valid():
                return Response(
                    {'error': action_serializer.errors['action'][0]},
                    status=status.HTTP_400_BAD_REQUEST
                )

        # Soft Delete
        if request.data.get('action') == 'delete':

            if not self.has_dynamic_user_permission(request, 'delete_user'):
                return Response(
                    {'error': 'You do not have permission to delete users.'},
                    status=status.HTTP_403_FORBIDDEN
                )

            user = get_object_or_404(
                User.objects.all(),
                pk=pk,
                status='Active'
            )

            if not self.can_delete_target(request, user):
                return Response(
                    {'error': 'You do not have permission.'},
                    status=status.HTTP_403_FORBIDDEN
                )

            if self.is_client_user(user):
                user.status = 'Inactive'
                user.modified_by = request.user

                user.save(update_fields=[
                    'status',
                    'modified_by',
                    'updated_at'
                ])

                return Response(
                    {
                        'message': 'Client deleted successfully.',
                        'id': user.id,
                        'status': user.status
                    },
                    status=status.HTTP_200_OK
                )

            user.status = 'Inactive'
            user.is_deleted = True
            user.modified_by = request.user

            user.save(update_fields=[
                'status',
                'is_deleted',
                'modified_by',
                'updated_at'
            ])

            return Response(
                {
                    'message': 'User deleted successfully.',
                    'id': user.id,
                    'status': user.status,
                    'is_deleted': user.is_deleted
                },
                status=status.HTTP_200_OK
            )

        # Full Update
        if not self.has_dynamic_user_permission(request, 'change_user'):
            return Response(
                {'error': 'You do not have permission to update users.'},
                status=status.HTTP_403_FORBIDDEN
            )

        try:
            request_data = self.parse_request_data(request)
        except ValidationError as exc:
            return Response(
                {'error': exc.detail},
                status=status.HTTP_400_BAD_REQUEST
            )

        user = get_object_or_404(
            User.objects.all(),
            pk=pk,
            status='Active'
        )

        if not self.can_update_target(request, user):
            return Response(
                {
                    'success': False,
                    'message': 'You do not have permission.',
                    'errors': {}
                },
                status=status.HTTP_403_FORBIDDEN
            )

        if (
            self.is_restricted_role(request)
            and self.is_profile_or_email_change(request_data)
        ):
            return Response(
                {
                    'success': False,
                    'message': 'You do not have permission.',
                    'errors': {}
                },
                status=status.HTTP_403_FORBIDDEN
            )

        request_data_serializer = UserUpdateSerializer(
            context={'request': request}
        )

        try:
            request_data_serializer.validate_request_data(request_data)
        except ValidationError as exc:
            return Response(
                {'error': exc.detail},
                status=status.HTTP_400_BAD_REQUEST
            )

        if self.is_admin(request) or self.is_super_admin(request):
            serializer_class = UserUpdateSerializer
        else:
            serializer_class = (
                UserClientSerializer if self.is_client_user(user)
                else UserUpdateSerializer
            )

        serializer = serializer_class(
            user,
            data=request_data,
            context={'request': request}
        )

        serializer.is_valid(raise_exception=True)

        if (
            hasattr(serializer, 'has_changes')
            and not serializer.has_changes(user, serializer.validated_data)
        ):
            response_serializer_class = (
                UserClientSerializer if self.is_client_user(user)
                else UserSerializer
            )

            return Response(
                {
                    'message': 'No updates required. User record is already up to date.',
                    'data': response_serializer_class(
                        user,
                        context={'request': request}
                    ).data
                },
                status=status.HTTP_200_OK
            )

        serializer.save(modified_by=request.user)

        response_serializer_class = (
            UserClientSerializer if self.is_client_user(user)
            else UserSerializer
        )

        return Response(
            {
                'message': 'User updated successfully.',
                'data': response_serializer_class(
                    user,
                    context={'request': request}
                ).data
            },
            status=status.HTTP_200_OK
        )

    def patch(self, request, pk):

        if not self.has_dynamic_user_permission(request, 'change_user'):
            return Response(
                {'error': 'You do not have permission to update users.'},
                status=status.HTTP_403_FORBIDDEN
            )

        try:
            request_data = self.parse_request_data(request)
        except ValidationError as exc:
            return Response(
                {'error': exc.detail},
                status=status.HTTP_400_BAD_REQUEST
            )

        user = get_object_or_404(
            User.objects.all(),
            pk=pk,
            status='Active'
        )

        if not self.can_update_target(request, user):
            return Response(
                {
                    'success': False,
                    'message': 'You do not have permission.',
                    'errors': {}
                },
                status=status.HTTP_403_FORBIDDEN
            )

        if (
            self.is_restricted_role(request)
            and self.is_profile_or_email_change(request_data)
        ):
            return Response(
                {
                    'success': False,
                    'message': 'You do not have permission.',
                    'errors': {}
                },
                status=status.HTTP_403_FORBIDDEN
            )

        if self.is_admin(request) or self.is_super_admin(request):
            serializer_class = UserUpdateSerializer
        else:
            serializer_class = (
                UserClientSerializer if self.is_client_user(user)
                else UserUpdateSerializer
            )

        serializer = serializer_class(
            user,
            data=request_data,
            partial=True,
            context={'request': request}
        )

        serializer.is_valid(raise_exception=True)
        serializer.save(modified_by=request.user)

        response_serializer_class = (
            UserClientSerializer if self.is_client_user(user)
            else UserSerializer
        )

        return Response(
            {
                'message': (
                    'Password changed successfully.'
                    if 'password' in request_data
                    else 'User updated successfully.'
                ),
                'data': response_serializer_class(
                    user,
                    context={'request': request}
                ).data
            },
            status=status.HTTP_200_OK
        )

    def delete(self, request, pk):
        return Response(
            {'message': 'DELETE method is not allowed.'},
            status=status.HTTP_405_METHOD_NOT_ALLOWED
        )

# 5. User JSON Profile Configuration API
class UserProfileDetailAPIView(APIView):
    renderer_classes = [JSONRenderer]
    authentication_classes = []
    permission_classes = [AllowAny]

    def get(self, request, pk):
        user = get_object_or_404(User, pk=pk)
        return Response(
            {'profiles': user.profiles},
            status=status.HTTP_200_OK
        )

    def put(self, request, pk):
        user = get_object_or_404(User, pk=pk)
        profiles_data = request.data.get('profiles', request.data)
        user.profiles = profiles_data
        user.save(update_fields=['profiles'])
        return Response(
            {'profiles': user.profiles},
            status=status.HTTP_200_OK
        )

    def patch(self, request, pk):
        user = get_object_or_404(User, pk=pk)
        current_profiles = (
            user.profiles if isinstance(user.profiles, dict) else {}
        )
        incoming_profiles = request.data.get('profiles', request.data)

        if isinstance(incoming_profiles, dict):
            current_profiles.update(incoming_profiles)

        user.profiles = current_profiles
        user.save(update_fields=['profiles'])
        return Response(
            {'profiles': user.profiles},
            status=status.HTTP_200_OK
        )

    def delete(self, request, pk):
        user = get_object_or_404(User, pk=pk)
        user.profiles = get_default_profile()
        user.save(update_fields=['profiles'])
        return Response(
            {'message': 'User profile reset/hard deleted successfully.'},
            status=status.HTTP_200_OK
        )

# 6. User Login and JWT Authentication API
class LoginAPIView(APIView):
    renderer_classes = [JSONRenderer]
    permission_classes = [AllowAny]
    serializer_class = LoginSerializer

    def post(self, request):
        serializer = LoginSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        return Response(
            serializer.validated_data,
            status=status.HTTP_200_OK
        )

# 7.Send Verification OTP API
class SendOTPAPIView(APIView):
    renderer_classes = [JSONRenderer]
    permission_classes = [AllowAny]
    serializer_class = SendOTPSerializer

    def post(self, request):
        serializer = SendOTPSerializer(data=request.data)

        if not serializer.is_valid():
            if 'active_user_not_found' in serializer.errors:
                return Response(
                    {'message': 'Active user not found.'},
                    status=status.HTTP_404_NOT_FOUND
                )

            serializer.is_valid(raise_exception=True)

        user = serializer.validated_data['user']

        otp = f'{secrets.randbelow(1000000):06d}'
        user.otp = otp
        user.is_otp_used = False
        user.otp_expires_at = timezone.now() + timedelta(minutes=5)
        user.save(
            update_fields=['otp', 'is_otp_used', 'otp_expires_at']
        )

        send_mail(
            subject='Your Verification OTP',
            message=f'Your OTP is {otp}. It expires in 5 minutes.',
            from_email=None,
            recipient_list=[user.email],
            fail_silently=False,
        )
        return Response(
            {'message': 'OTP sent successfully.'},
            status=status.HTTP_200_OK
        )

# 8. Verify OTP API
class VerifyOTPAPIView(APIView):
    renderer_classes = [JSONRenderer]
    permission_classes = [AllowAny]
    serializer_class = VerifyOTPSerializer

    def post(self, request):
        serializer = VerifyOTPSerializer(data=request.data)

        if not serializer.is_valid():
            errors = serializer.errors

            if 'active_user_not_found' in errors:
                return Response(
                    {'message': 'Active user not found.'},
                    status=status.HTTP_404_NOT_FOUND
                )

            if 'invalid_otp' in errors:
                return Response(
                    {'message': 'Invalid or expired OTP.'},
                    status=status.HTTP_400_BAD_REQUEST
                )

            serializer.is_valid(raise_exception=True)

        user = serializer.validated_data['user']

        user.is_otp_used = True
        user.otp = ''
        user.otp_expires_at = None
        user.save(
            update_fields=['otp', 'is_otp_used', 'otp_expires_at']
        )

        return Response(
            {'message': 'OTP verified successfully.'},
            status=status.HTTP_200_OK
        )

# 9. Forgot Password and Send OTP API
class ForgotPasswordAPIView(APIView):
    renderer_classes = [JSONRenderer]
    permission_classes = [AllowAny]
    serializer_class = SendOTPSerializer

    def post(self, request):
        serializer = SendOTPSerializer(data=request.data)

        if not serializer.is_valid():
            if 'active_user_not_found' in serializer.errors:
                return Response(
                    {'message': 'Active user not found.'},
                    status=status.HTTP_404_NOT_FOUND
                )

            serializer.is_valid(raise_exception=True)

        user = serializer.validated_data['user']

        otp = f'{secrets.randbelow(1000000):06d}'
        user.otp = otp
        user.is_otp_used = False
        user.otp_expires_at = timezone.now() + timedelta(minutes=5)
        user.save(
            update_fields=['otp', 'is_otp_used', 'otp_expires_at']
        )

        send_mail(
            subject='Password Reset OTP',
            message=(
                f'Hello {user.first_name},\n\n'
                f'Your password reset OTP is {otp}.\n'
                'This OTP expires in 5 minutes.\n\n'
                'If you did not request a password reset, '
                'please ignore this email.'
            ),
            from_email=None,
            recipient_list=[user.email],
            fail_silently=False,
        )
        return Response(
            {'message': 'Password reset OTP sent successfully.'},
            status=status.HTTP_200_OK
        )

# 10. Reset Password API
class ResetPasswordAPIView(APIView):
    renderer_classes = [JSONRenderer]
    permission_classes = [AllowAny]
    serializer_class = ResetPasswordSerializer

    def post(self, request):
        serializer = ResetPasswordSerializer(data=request.data)

        if not serializer.is_valid():
            errors = serializer.errors

            if 'active_user_not_found' in errors:
                return Response(
                    {'message': 'Active user not found.'},
                    status=status.HTTP_404_NOT_FOUND
                )

            if 'invalid_otp' in errors:
                return Response(
                    {'message': 'Invalid or expired password reset OTP.'},
                    status=status.HTTP_400_BAD_REQUEST
                )

            serializer.is_valid(raise_exception=True)

        user = serializer.validated_data['user']
        new_password = serializer.validated_data['new_password']

        user.set_password(new_password)
        user.is_otp_used = True
        user.otp = ''
        user.otp_expires_at = None
        user.save()

        return Response(
            {'message': 'Password reset successfully.'},
            status=status.HTTP_200_OK
        )

# 11. Client List, Search, Filters, Pagination and Create API
class ClientListCreateAPIView(APIView):
    renderer_classes = [JSONRenderer]
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]
    serializer_class = ClientSerializer

    def has_profile_permission(self, request, codename):
        profile = getattr(request.user, 'profile', None)

        if profile and profile.name == 'Super Admin':
            return True

        if not profile:
            return False

        return profile.permissions.filter(
            codename=codename,
            content_type__app_label='users'
        ).exists()

    # Get Clients
    def get(self, request):

        if not self.has_profile_permission(request, 'view_client'):
            return Response(
                {'error': 'You do not have permission to view clients.'},
                status=status.HTTP_403_FORBIDDEN
            )

        query_serializer = ClientListQuerySerializer(
            data=request.query_params
        )

        if not query_serializer.is_valid():
            error = next(iter(query_serializer.errors.values()))[0]
            return Response(
                {'error': str(error)},
                status=status.HTTP_400_BAD_REQUEST
            )

        validated_filters = query_serializer.validated_data

        client_status = validated_filters.get('status', 'Active')
        date_from = validated_filters.get('date_from', '')
        date_to = validated_filters.get('date_to', '')

        clients = Client.objects.filter(
            status__iexact=client_status
        ).order_by('created_at')

        # Search Filter
        search = request.query_params.get('search', '').strip()

        if search:
            clients = clients.filter(
                Q(first_name__icontains=search) |
                Q(last_name__icontains=search) |
                Q(email_id__icontains=search) |
                Q(contact_no__icontains=search) |
                Q(country__icontains=search) |
                Q(address__icontains=search)
            )

        # Country Filter
        country = request.query_params.get('country', '').strip()

        if country:
            clients = clients.filter(
                country__icontains=country
            )

        # Created Date Range Filter
        if date_from:
            clients = clients.filter(
                created_at__date__gte=parse_date(date_from)
            )

        if date_to:
            clients = clients.filter(
                created_at__date__lte=parse_date(date_to)
            )

        # Pagination
        paginator = ClientPagination()

        paginated_clients = paginator.paginate_queryset(
            clients,
            request
        )

        serializer = ClientSerializer(
            paginated_clients,
            many=True,
            context={'request': request}
        )

        return paginator.get_paginated_response(serializer.data)

    # Create Client
    def post(self, request):

        if not self.has_profile_permission(request, 'add_client'):
            return Response(
                {'error': 'You do not have permission to create clients.'},
                status=status.HTTP_403_FORBIDDEN
            )

        serializer = ClientSerializer(
            data=request.data,
            context={'request': request}
        )

        serializer.is_valid(raise_exception=True)

        client = serializer.save(
            created_by=request.user,
            modified_by=request.user
        )

        return Response(
            ClientSerializer(
                client,
                context={'request': request}
            ).data,
            status=status.HTTP_201_CREATED
        )

# 12. Retrieve, Update and Soft Delete Client API
class ClientDetailAPIView(APIView):
    renderer_classes = [JSONRenderer]
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]
    serializer_class = ClientSerializer

    def has_profile_permission(self, request, codename):
        profile = getattr(request.user, 'profile', None)

        if profile and profile.name == 'Super Admin':
            return True

        if not profile:
            return False

        return profile.permissions.filter(
            codename=codename,
            content_type__app_label='users'
        ).exists()

    def get(self, request, pk):

        if not self.has_profile_permission(request, 'view_client'):
            return Response(
                {'error': 'You do not have permission to view clients.'},
                status=status.HTTP_403_FORBIDDEN
            )

        client = get_object_or_404(Client, pk=pk, status='Active')
        serializer = ClientSerializer(
            client,
            context={'request': request}
        )
        return Response(serializer.data)

    def put(self, request, pk):
        client = get_object_or_404(Client, pk=pk)

        if request.data.get('action') == 'delete':

            if not self.has_profile_permission(request, 'delete_client'):
                return Response(
                    {'error': 'You do not have permission to delete clients.'},
                    status=status.HTTP_403_FORBIDDEN
                )

            client.status = 'Inactive'
            client.save(update_fields=['status'])

            return Response(
                {
                    'message': 'Client deleted successfully.',
                    'id': client.id,
                    'status': client.status
                },
                status=status.HTTP_200_OK
            )

        if not self.has_profile_permission(request, 'change_client'):
            return Response(
                {'error': 'You do not have permission to update clients.'},
                status=status.HTTP_403_FORBIDDEN
            )

        serializer = ClientSerializer(
            client,
            data=request.data,
            context={'request': request}
        )
        serializer.is_valid(raise_exception=True)
        user = request.user if request.user.is_authenticated else None
        serializer.save(modified_by=user)
        return Response(serializer.data)

    def patch(self, request, pk):

        if not self.has_profile_permission(request, 'change_client'):
            return Response(
                {'error': 'You do not have permission to update clients.'},
                status=status.HTTP_403_FORBIDDEN
            )

        client = get_object_or_404(Client, pk=pk)
        serializer = ClientSerializer(
            client,
            data=request.data,
            partial=True,
            context={'request': request}
        )
        serializer.is_valid(raise_exception=True)
        user = request.user if request.user.is_authenticated else None
        serializer.save(modified_by=user)
        return Response(serializer.data)

#13. Project List, Search, Filters, Pagination and Create API
class ProjectListCreateAPIView(APIView):
    renderer_classes = [JSONRenderer]
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]
    parser_classes = [JSONParser, MultiPartParser, FormParser]
    serializer_class = ProjectSerializer

    def has_project_permission(self, user, codename):

        profile = getattr(user, 'profile', None)

        if not profile:
            return False

        return profile.permissions.filter(
            codename=codename,
            content_type__app_label='users'
        ).exists()

    def get(self, request):

        user = request.user
        profile = getattr(user, 'profile', None)
        role = profile.name if profile else ''

        if role not in ['Super Admin', 'Admin']:

            if not self.has_project_permission(user, 'view_project'):
                return Response(
                    {
                        'error': 'You do not have permission to view projects.'
                    },
                    status=status.HTTP_403_FORBIDDEN
                )

        query_serializer = ProjectListQuerySerializer(
            data=request.query_params
        )

        if not query_serializer.is_valid():
            errors = query_serializer.errors

            if (
                'client_id' in errors
                and 'Client does not exist.' in str(errors['client_id'])
            ):
                return Response(
                    {'error': 'Client does not exist.'},
                    status=status.HTTP_404_NOT_FOUND
                )

            if (
                'manager_id' in errors
                and 'Manager does not exist.' in str(errors['manager_id'])
            ):
                return Response(
                    {'error': 'Manager does not exist.'},
                    status=status.HTTP_404_NOT_FOUND
                )

            error = next(iter(errors.values()))[0]

            return Response(
                {'error': str(error)},
                status=status.HTTP_400_BAD_REQUEST
            )

        validated_filters = query_serializer.validated_data

        # 1. Status Filter
        project_record_status = validated_filters.get(
            'status', 'Active'
        )

        projects = Project.objects.filter(
            status__iexact=project_record_status,
            is_deleted=False
        ).order_by('id').prefetch_related('project_mappings')

        # 2. Project Visibility
        if role == 'Super Admin':
            pass

        elif role == 'Admin':
            pass

        elif role == 'Manager':

            projects = projects.filter(
                Q(created_by=user) |
                Q(assigned_manager=user)
            ).distinct()

        elif role == 'Team Leader':

            projects = projects.filter(
                Q(created_by=user) |
                Q(project_mappings__assign_to=user)
            ).distinct()

        elif role == 'Developer':

            projects = projects.filter(
                Q(created_by=user) |
                Q(project_mappings__developers=user)
            ).distinct()

        elif role == 'Client' or user.is_client:

            projects = projects.filter(
                user_client=user
            )

        else:

            # Custom roles can view their own created projects.
            projects = projects.filter(
                created_by=user
            )

        if not projects.exists():

            return Response(
                {
                    'message': 'No projects are assigned to you.',
                    'count': 0,
                    'results': []
                },
                status=status.HTTP_200_OK
            )

        # 3. Project Mapping ID Validation
        mapping_id = request.query_params.get('mapping_id')

        if mapping_id:

            mapping = ProjectMapping.objects.filter(
                id=mapping_id
            ).first()

            if not mapping:
                return Response(
                    {
                        'message': 'Project mapping does not exist.'
                    },
                    status=status.HTTP_404_NOT_FOUND
                )

            if not projects.filter(
                project_mappings__id=mapping.id
            ).exists():

                return Response(
                    {
                        'message': 'This project mapping is not assigned to you or you do not have permission to access it.'
                    },
                    status=status.HTTP_403_FORBIDDEN
                )

            projects = projects.filter(
                project_mappings__id=mapping.id
            ).distinct()

        # 4. Project ID and Project Mapping ID Filters
        project_id = request.query_params.get(
            'project_id', ''
        ).strip()

        mapping_id = request.query_params.get(
            'mapping_id',
            request.query_params.get('id', '')
        ).strip()

        if project_id:

            try:
                project_id = int(project_id)

                if project_id <= 0:
                    raise ValueError

            except (TypeError, ValueError):

                return Response(
                    {
                        'error': 'Project ID must be a valid positive integer.'
                    },
                    status=status.HTTP_400_BAD_REQUEST
                )

            projects = projects.filter(
                id=project_id
            )

        if mapping_id:

            try:
                mapping_id = int(mapping_id)

                if mapping_id <= 0:
                    raise ValueError

            except (TypeError, ValueError):

                return Response(
                    {
                        'error': 'Project Mapping ID must be a valid positive integer.'
                    },
                    status=status.HTTP_400_BAD_REQUEST
                )

            projects = projects.filter(
                project_mappings__id=mapping_id
            ).distinct()

        # 5. Search Filter
        search = request.query_params.get(
            'search', ''
        ).strip()

        if search:

            for word in search.split():

                projects = projects.filter(
                    Q(project_title__icontains=word) |
                    Q(project_type_master__name__icontains=word) |
                    Q(description__icontains=word) |
                    Q(client__first_name__icontains=word) |
                    Q(client__last_name__icontains=word) |
                    Q(client__email_id__icontains=word) |
                    Q(assigned_manager__first_name__icontains=word) |
                    Q(assigned_manager__last_name__icontains=word) |
                    Q(assigned_manager__username__icontains=word) |
                    Q(assigned_manager__email__icontains=word)
                )

        # 6. Project Title Filter
        project_title = request.query_params.get(
            'project_title', ''
        ).strip()

        if project_title:

            projects = projects.filter(
                project_title__icontains=project_title
            )

        # 7. Project Type Filter
        project_type = request.query_params.get(
            'project_type', ''
        ).strip()

        if project_type:

            projects = projects.filter(
                project_type_master__name__icontains=project_type
            )

        # 8. Description Filter
        description = request.query_params.get(
            'description', ''
        ).strip()

        if description:

            projects = projects.filter(
                description__icontains=description
            )

        # 9. Project Status Filter
        project_status = request.query_params.get(
            'project_status', ''
        ).strip()

        if project_status:

            projects = projects.filter(
                project_status_master__name__iexact=project_status
            )

        # 10. Client ID Filter
        client_id = validated_filters.get(
            'client_id', ''
        )

        if client_id:

            projects = projects.filter(
                client_id=int(client_id)
            )

        # 11. Client First Name, Last Name and Email Filters
        client_first_name = request.query_params.get(
            'client_first_name', ''
        ).strip()

        client_last_name = request.query_params.get(
            'client_last_name', ''
        ).strip()

        client_email = request.query_params.get(
            'client_email', ''
        ).strip()

        if client_first_name:

            projects = projects.filter(
                client__first_name__icontains=client_first_name
            )

        if client_last_name:

            projects = projects.filter(
                client__last_name__icontains=client_last_name
            )

        if client_email:

            projects = projects.filter(
                client__email_id__icontains=client_email
            )

        # 12. Manager ID Filter
        manager_id = validated_filters.get(
            'manager_id', ''
        )

        if manager_id:

            projects = projects.filter(
                assigned_manager_id=int(manager_id)
            )

        # 13. Manager Details and Role Filters
        manager_first_name = request.query_params.get(
            'manager_first_name', ''
        ).strip()

        manager_last_name = request.query_params.get(
            'manager_last_name', ''
        ).strip()

        manager_username = request.query_params.get(
            'manager_username', ''
        ).strip()

        manager_email = request.query_params.get(
            'manager_email', ''
        ).strip()

        manager_role = request.query_params.get(
            'manager_role', ''
        ).strip()

        if manager_role:

            projects = projects.filter(
                assigned_manager__profile__name__icontains=manager_role
            )

        if manager_first_name:

            projects = projects.filter(
                assigned_manager__first_name__icontains=manager_first_name
            )

        if manager_last_name:

            projects = projects.filter(
                assigned_manager__last_name__icontains=manager_last_name
            )

        if manager_username:

            projects = projects.filter(
                assigned_manager__username__icontains=manager_username
            )

        if manager_email:

            projects = projects.filter(
                assigned_manager__email__icontains=manager_email
            )

        # 14. Completion Date From
        date_from = validated_filters.get(
            'date_from', ''
        )

        if date_from:

            projects = projects.filter(
                date_of_completion__gte=parse_date(date_from)
            )

        # 15. Completion Date To
        date_to = validated_filters.get(
            'date_to', ''
        )

        if date_to:

            projects = projects.filter(
                date_of_completion__lte=parse_date(date_to)
            )

        # 16. Creation Date From
        created_from = validated_filters.get(
            'created_from', ''
        )

        if created_from:

            projects = projects.filter(
                created_at__date__gte=parse_date(created_from)
            )

        # 17. Creation Date To
        created_to = validated_filters.get(
            'created_to', ''
        )

        if created_to:

            projects = projects.filter(
                created_at__date__lte=parse_date(created_to)
            )

        # 18. Team Leader Response
        if role == 'Team Leader':

            serializer = ProjectSerializer(
                projects,
                many=True,
                context={'request': request}
            )

            project_data = serializer.data

            for project in project_data:
                project.pop('assigned_by', None)

            return Response(
                {
                    'count': projects.count(),
                    'data': project_data
                },
                status=status.HTTP_200_OK
            )

        # 19. Pagination
        paginator = ClientPagination()

        paginated_projects = paginator.paginate_queryset(
            projects,
            request
        )

        serializer = ProjectSerializer(
            paginated_projects,
            many=True,
            context={'request': request}
        )

        project_data = serializer.data

        return paginator.get_paginated_response(
            project_data
        )

    def post(self, request):

        user = request.user
        profile = getattr(user, 'profile', None)
        role = profile.name if profile else ''

        if role not in ['Super Admin', 'Admin']:

            if not self.has_project_permission(
                user,
                'add_project'
            ):

                return Response(
                    {
                        'error': 'You do not have permission to create projects.'
                    },
                    status=status.HTTP_403_FORBIDDEN
                )

        serializer = ProjectSerializer(
            data=request.data,
            context={'request': request}
        )

        serializer.is_valid(raise_exception=True)

        project = serializer.save(
            created_by=user,
            modified_by=None,
            status='Active'
        )

        response_serializer = ProjectSerializer(
            project,
            context={
                'request': request,
                'is_create_response': True,
                'payload_fields': set(request.data.keys())
            }
        )

        return Response(
            response_serializer.data,
            status=status.HTTP_201_CREATED
        )

# 14. Project Retrieve, Update, Partial Update and Soft Delete API
class ProjectDetailAPIView(APIView):
    renderer_classes = [JSONRenderer]
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]
    parser_classes = [JSONParser, MultiPartParser, FormParser]
    serializer_class = ProjectSerializer

    def get_role(self, user):
        profile = getattr(user, 'profile', None)
        return profile.name.strip() if profile else ''

    def has_project_permission(self, request, codename):
        profile = getattr(request.user, 'profile', None)

        if not profile:
            return False

        return profile.permissions.filter(
            codename=codename,
            content_type__app_label='users'
        ).exists()

    def is_super_admin(self, user):
        return self.get_role(user) == 'Super Admin'

    def get_user_projects(self, request):
        user = request.user
        role = self.get_role(user)

        projects = Project.objects.filter(
            is_deleted=False
        )

        if role in ['Super Admin', 'Admin']:
            return projects

        elif role == 'Manager':
            projects = projects.filter(
                Q(created_by=user) |
                Q(assigned_manager=user)
            )

        elif role == 'Team Leader':
            projects = projects.filter(
                Q(created_by=user) |
                Q(project_mappings__assign_to=user)
            ).distinct()

        elif role == 'Developer':
            projects = projects.filter(
                Q(created_by=user) |
                Q(project_mappings__developers=user)
            ).distinct()

        elif role == 'Client' or user.is_client:
            projects = projects.filter(
                user_client=user
            )

        else:
            projects = projects.filter(
                created_by=user
            )

        return projects

    def get_project(self, request, pk):
        return get_object_or_404(
            self.get_user_projects(request),
            pk=pk
        )

    def get_restricted_fields(self, project, user):
        
        allowed_fields = {
            'status',
            'description'
        }

        creator_role = (
            self.get_role(project.created_by)
            if project.created_by else ''
        )

        if creator_role in ['Super Admin', 'Admin']:
            allowed_fields.add('new_attachments')
            allowed_fields.add('delete_attachment_ids')

        # Assigned Manager can add attachments to their assigned project.
        if (
            self.get_role(user) == 'Manager'
            and project.assigned_manager_id == user.id
        ):
            allowed_fields.add('new_attachments')

        return allowed_fields

    def check_update_permission(self, request):
        if self.is_super_admin(request.user):
            return True

        return self.has_project_permission(
            request,
            'change_project'
        )

    def get(self, request, pk):
        user = request.user
        role = self.get_role(user)

        # Admin and Super Admin retain their existing GET access.
        # Client access also retains its existing behavior.
        if role not in ['Super Admin', 'Admin', 'Client'] and not user.is_client:
            if not self.has_project_permission(request, 'view_project'):
                return Response(
                    {'error': 'You do not have permission to view projects.'},
                    status=status.HTTP_403_FORBIDDEN
                )

        project = self.get_project(request, pk)

        serializer = ProjectSerializer(
            project,
            context={'request': request}
        )

        return Response(serializer.data)

    def put(self, request, pk):
        user = request.user
        role = self.get_role(user)

        # Soft delete
        if request.data.get('action') == 'delete':

            if set(request.data.keys()) != {'action'}:
                return Response(
                    {'error': 'Only action is allowed when deleting a project.'},
                    status=status.HTTP_400_BAD_REQUEST
                )

            if not self.is_super_admin(user):

                if not self.has_project_permission(request, 'delete_project'):
                    return Response(
                        {'error': 'You do not have permission to delete projects.'},
                        status=status.HTTP_403_FORBIDDEN
                    )

            project = self.get_project(request, pk)

            # Only Super Admin can delete any project.
            # Other users can delete only projects created by themselves.
            if not self.is_super_admin(user) and project.created_by_id != user.id:
                return Response(
                    {'error': 'You can only delete projects created by you.'},
                    status=status.HTTP_403_FORBIDDEN
                )

            if project.status != 'Active':
                return Response(
                    {'error': 'Only active projects can be deleted.'},
                    status=status.HTTP_400_BAD_REQUEST
                )

            project.status = 'Inactive'
            project.is_deleted = True

            project.save(update_fields=[
                'status',
                'is_deleted'
            ])

            return Response(
                {
                    'message': 'Project deleted successfully.',
                    'id': project.id,
                    'status': project.status,
                    'is_deleted': project.is_deleted
                },
                status=status.HTTP_200_OK
            )

        # Update permission
        if not self.check_update_permission(request):
            return Response(
                {'error': 'You do not have permission to update projects.'},
                status=status.HTTP_403_FORBIDDEN
            )

        project = self.get_project(request, pk)

        is_creator = project.created_by_id == user.id

        # Non-creators can update only restricted fields.
        if not self.is_super_admin(user) and not is_creator:
            allowed_fields = self.get_restricted_fields(project, user)

            if (
                not request.data
                or not set(request.data.keys()).issubset(allowed_fields)
            ):
                return Response(
                    {
                        'error': 'You can only update project status and description.'
                    },
                    status=status.HTTP_403_FORBIDDEN
                )

            serializer = ProjectSerializer(
                project,
                data=request.data,
                partial=True,
                context={'request': request}
            )

        else:
            serializer = ProjectSerializer(
                project,
                data=request.data,
                context={'request': request}
            )

        serializer.is_valid(raise_exception=True)
        serializer.save(modified_by=user)

        return Response(serializer.data)

    def patch(self, request, pk):
        user = request.user

        # Update permission
        if not self.check_update_permission(request):
            return Response(
                {'error': 'You do not have permission to update projects.'},
                status=status.HTTP_403_FORBIDDEN
            )

        project = self.get_project(request, pk)

        is_creator = project.created_by_id == user.id

        # Non-creators can update only restricted fields.
        if not self.is_super_admin(user) and not is_creator:
            allowed_fields = self.get_restricted_fields(project, user)

            if (
                not request.data
                or not set(request.data.keys()).issubset(allowed_fields)
            ):
                return Response(
                    {
                        'error': 'You can only update project status and description.'
                    },
                    status=status.HTTP_403_FORBIDDEN
                )

        serializer = ProjectSerializer(
            project,
            data=request.data,
            partial=True,
            context={'request': request}
        )

        serializer.is_valid(raise_exception=True)
        serializer.save(modified_by=user)

        return Response(serializer.data)

# 15. Profile List and Create API
class ProfileListAPIView(APIView):

    renderer_classes = [JSONRenderer]
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    # Check dynamically assigned profile permission
    def has_profile_permission(self, request, codename):

        profile = getattr(request.user, 'profile', None)

        if not profile:
            return False

        # Super Admin has unrestricted access
        if profile.name == 'Super Admin':
            return True

        return profile.permissions.filter(
            codename=codename,
            content_type__app_label='users'
        ).exists()

    # No created_by restriction.
    # Action permission is checked separately.
    def has_profile_object_permission(self, request, profile):

        user_profile = getattr(request.user, 'profile', None)

        if not user_profile:
            return False

        if user_profile.name == 'Super Admin':
            return True

        return True

    # Get Profiles / Users assigned to a Profile
    def get(self, request):

        if not self.has_profile_permission(request, 'view_profile'):
            return Response(
                {'error': 'You do not have permission.'},
                status=status.HTTP_403_FORBIDDEN
            )

        query_serializer = ProfileRoleQuerySerializer(
            data=request.query_params
        )

        if not query_serializer.is_valid():
            return Response(
                {'detail': 'Not found.'},
                status=status.HTTP_404_NOT_FOUND
            )

        profile = query_serializer.validated_data.get('profile')

        if profile:

            users = profile.users.filter(
                status='Active'
            ).order_by('id')

            serializer = UserSerializer(
                users,
                many=True,
                context={'request': request}
            )

            return Response(
                {
                    'profile_id': profile.id,
                    'profile_name': profile.name,
                    'total_users': users.count(),
                    'users': serializer.data
                },
                status=status.HTTP_200_OK
            )

        profiles = Profile.objects.all().order_by('id')

        serializer = ProfileCRUDSerializer(
            profiles,
            many=True
        )

        return Response(
            serializer.data,
            status=status.HTTP_200_OK
        )

    # Create Profile
    def post(self, request, pk=None):

        if pk is not None:
            return Response(
                {
                    'error': 'Profile ID cannot be provided when creating a profile.'
                },
                status=status.HTTP_400_BAD_REQUEST
            )

        if not self.has_profile_permission(request, 'add_profile'):
            return Response(
                {'error': 'You do not have permission.'},
                status=status.HTTP_403_FORBIDDEN
            )

        serializer = ProfileCRUDSerializer(
            data=request.data
        )

        serializer.is_valid(raise_exception=True)

        serializer.save(created_by=request.user)

        return Response(
            serializer.data,
            status=status.HTTP_201_CREATED
        )

    # Update Profile
    def put(self, request, pk=None):

        if pk is None:
            return Response(
                {'error': 'Profile ID is required for update.'},
                status=status.HTTP_400_BAD_REQUEST
            )

        if not self.has_profile_permission(request, 'change_profile'):
            return Response(
                {'error': 'You do not have permission.'},
                status=status.HTTP_403_FORBIDDEN
            )

        profile = Profile.objects.filter(pk=pk).first()

        if not profile:
            return Response(
                {'error': 'Profile not found.'},
                status=status.HTTP_404_NOT_FOUND
            )

        if not self.has_profile_object_permission(request, profile):
            return Response(
                {'error': 'You do not have permission to update this profile.'},
                status=status.HTTP_403_FORBIDDEN
            )

        serializer = ProfileCRUDSerializer(
            profile,
            data=request.data
        )

        serializer.is_valid(raise_exception=True)

        serializer.save(modified_by=request.user)

        return Response(
            {
                'message': 'Profile updated successfully.',
                'data': serializer.data
            },
            status=status.HTTP_200_OK
        )

    # Partial Update Profile
    def patch(self, request, pk=None):

        if pk is None:
            return Response(
                {'error': 'Profile ID is required for update.'},
                status=status.HTTP_400_BAD_REQUEST
            )

        if not self.has_profile_permission(request, 'change_profile'):
            return Response(
                {'error': 'You do not have permission.'},
                status=status.HTTP_403_FORBIDDEN
            )

        profile = Profile.objects.filter(pk=pk).first()

        if not profile:
            return Response(
                {'error': 'Profile not found.'},
                status=status.HTTP_404_NOT_FOUND
            )

        if not self.has_profile_object_permission(request, profile):
            return Response(
                {'error': 'You do not have permission to update this profile.'},
                status=status.HTTP_403_FORBIDDEN
            )

        serializer = ProfileCRUDSerializer(
            profile,
            data=request.data,
            partial=True
        )

        serializer.is_valid(raise_exception=True)

        serializer.save(modified_by=request.user)

        return Response(
            {
                'message': 'Profile updated successfully.',
                'data': serializer.data
            },
            status=status.HTTP_200_OK
        )

    # Delete Profile
    def delete(self, request, pk=None):

        if pk is None:
            return Response(
                {'error': 'Profile ID is required for delete.'},
                status=status.HTTP_400_BAD_REQUEST
            )

        if not self.has_profile_permission(request, 'delete_profile'):
            return Response(
                {'error': 'You do not have permission.'},
                status=status.HTTP_403_FORBIDDEN
            )

        profile = Profile.objects.filter(pk=pk).first()

        if not profile:
            return Response(
                {'error': 'Profile not found.'},
                status=status.HTTP_404_NOT_FOUND
            )

        if not self.has_profile_object_permission(request, profile):
            return Response(
                {'error': 'You do not have permission to delete this profile.'},
                status=status.HTTP_403_FORBIDDEN
            )

        # Do not delete a profile assigned to users
        if profile.users.filter(
            status='Active',
            is_deleted=False
        ).exists():

            return Response(
                {
                    'message': 'This profile is currently in use and cannot be deleted.'
                },
                status=status.HTTP_400_BAD_REQUEST
            )

        profile_name = profile.name

        try:
            # Remove profile reference from inactive/deleted users
            profile.users.exclude(
                status='Active',
                is_deleted=False
            ).update(profile=None)

            profile.delete()

        except ProtectedError:
            return Response(
                {
                    'message': 'This profile is currently in use and cannot be deleted.'
                },
                status=status.HTTP_400_BAD_REQUEST
            )

        return Response(
            {
                'message': f'Profile {profile_name} deleted successfully.'
            },
            status=status.HTTP_200_OK
        )

#16 ProfiledetailAPIView
class ProfileDetailAPIView(APIView):

    renderer_classes = [JSONRenderer]
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    # Check dynamically assigned profile permission
    def has_profile_permission(self, request, codename):

        profile = getattr(request.user, 'profile', None)

        if not profile:
            return False

        # Super Admin has unrestricted access
        if profile.name == 'Super Admin':
            return True

        return profile.permissions.filter(
            codename=codename,
            content_type__app_label='users'
        ).exists()

    # No created_by ownership restriction
    def has_profile_object_permission(self, request, profile):

        user_profile = getattr(request.user, 'profile', None)

        if not user_profile:
            return False

        return True

    # Validate Profile ID and action
    def get_profile(self, pk, action):

        serializer = ProfileDetailActionSerializer(
            data={'pk': pk},
            context={
                'action': action,
                'request_data': self.request.data
            }
        )

        if not serializer.is_valid():

            errors = serializer.errors

            if 'profile_in_use' in errors:
                return None, Response(
                    {
                        'message': str(errors['profile_in_use'][0])
                    },
                    status=status.HTTP_400_BAD_REQUEST
                )

            return None, Response(
                {
                    'error': 'Invalid profile ID or profile not found.'
                },
                status=status.HTTP_404_NOT_FOUND
            )

        return serializer.validated_data['profile'], None

    # Get Single Profile
    def get(self, request, pk):

        if not self.has_profile_permission(request, 'view_profile'):
            return Response(
                {
                    'error': 'You do not have permission.'
                },
                status=status.HTTP_403_FORBIDDEN
            )

        profile = Profile.objects.filter(pk=pk).first()

        if not profile:
            return Response(
                {
                    'error': 'Profile not found.'
                },
                status=status.HTTP_404_NOT_FOUND
            )

        serializer = ProfileCRUDSerializer(profile)

        return Response(
            serializer.data,
            status=status.HTTP_200_OK
        )

    # Update Profile
    def put(self, request, pk):

        if not self.has_profile_permission(request, 'change_profile'):
            return Response(
                {'error': 'You do not have permission.'},
                status=status.HTTP_403_FORBIDDEN
            )

        profile, error_response = self.get_profile(pk, 'put')

        if error_response:
            return error_response

        if not self.has_profile_object_permission(request, profile):
            return Response(
                {
                    'error': 'You do not have permission to update this profile.'
                },
                status=status.HTTP_403_FORBIDDEN
            )

        serializer = ProfileCRUDSerializer(
            profile,
            data=request.data,
            partial=True
        )

        serializer.is_valid(raise_exception=True)
        profile = serializer.save(modified_by=request.user)

        response_data = {
            'id': profile.id,
            'role': profile.name,
            'is_default': profile.is_default
        }

        if 'permissions' in request.data:
            response_data['permissions'] = [
                {
                    'id': permission.id,
                    'code_name': permission.codename,
                    'label': permission.name
                }
                for permission in profile.permissions.all()
            ]
        return Response(
            {
                'message': 'Profile updated successfully.',
                'data': response_data
            },
            status=status.HTTP_200_OK
        )

    # Partial Update Profile
    def patch(self, request, pk):

        if not self.has_profile_permission(request, 'change_profile'):
            return Response(
                {'error': 'You do not have permission.'},
                status=status.HTTP_403_FORBIDDEN
            )

        profile, error_response = self.get_profile(pk, 'patch')

        if error_response:
            return error_response

        if not self.has_profile_object_permission(request, profile):
            return Response(
                {
                    'error': 'You do not have permission to update this profile.'
                },
                status=status.HTTP_403_FORBIDDEN
            )

        serializer = ProfileCRUDSerializer(
            profile,
            data=request.data,
            partial=True
        )

        serializer.is_valid(raise_exception=True)
        profile = serializer.save(modified_by=request.user)

        response_data = {
            'id': profile.id,
            'role': profile.name,
            'is_default': profile.is_default
        }

        if 'permissions' in request.data:
            response_data['permissions'] = [
                {
                    'id': permission.id,
                    'code_name': permission.codename,
                    'label': permission.name
                }
                for permission in profile.permissions.all()
            ]

        return Response(
            {
                'message': 'Profile updated successfully.',
                'data': response_data
            },
            status=status.HTTP_200_OK
        )

    # Delete Profile
    def delete(self, request, pk):

        if not self.has_profile_permission(request, 'delete_profile'):
            return Response(
                {'error': 'You do not have permission.'},
                status=status.HTTP_403_FORBIDDEN
            )

        profile, error_response = self.get_profile(pk, 'delete')

        if error_response:
            return error_response

        if not self.has_profile_object_permission(request, profile):
            return Response(
                {
                    'error': 'You do not have permission to delete this profile.'
                },
                status=status.HTTP_403_FORBIDDEN
            )

        # Do not delete a profile assigned to users
        # Do not delete a profile assigned to active users
        if profile.users.filter(
            status='Active',
            is_deleted=False
        ).exists():

            return Response(
                {
                    'message': 'This profile is currently assigned to active users and cannot be deleted.'
                },
                status=status.HTTP_400_BAD_REQUEST
            )

        profile_name = profile.name

        try:
            profile.delete()

        except ProtectedError:
            return Response(
                {
                    'message': 'This profile is currently in use and cannot be deleted.'
                },
                status=status.HTTP_400_BAD_REQUEST
            )

        return Response(
            {
                'message': f'Profile {profile_name} deleted successfully.'
            },
            status=status.HTTP_200_OK
        )

# 17 Get Users by Profile API
class ProfileUsersAPIView(APIView):

    renderer_classes = [JSONRenderer]
    authentication_classes = []
    permission_classes = [AllowAny]

    def get(self, request):

        query_serializer = ProfileUsersQuerySerializer(
            data=request.query_params
        )

        if not query_serializer.is_valid():

            errors = query_serializer.errors

            if 'role' in errors and str(errors['role'][0]) == 'Please provide role parameter.':
                return Response(
                    {"error": "Please provide role parameter."},
                    status=status.HTTP_400_BAD_REQUEST
                )

            return Response(
                {"detail": "Not found."},
                status=status.HTTP_404_NOT_FOUND
            )

        profile = query_serializer.validated_data['role']

        users = profile.users.filter(
            status='Active'
        ).order_by('id')

        serializer = UserSerializer(
            users,
            many=True,
            context={'request': request}
        )

        return Response(
            {
                "profile_id": profile.id,
                "profile_name": profile.name,
                "total_users": users.count(),
                "users": serializer.data
            },
            status=status.HTTP_200_OK
        )

# 18. Restore Inactive Users API
class UserRestoreAPIView(APIView):

    renderer_classes = [JSONRenderer]
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def post(self, request, pk=None):

        if pk is not None:

            user = User.objects.filter(pk=pk).first()

            if user is None:
                return Response(
                    {"error": "User not found."},
                    status=status.HTTP_404_NOT_FOUND
                )

            if user.status == 'Active' and not user.is_deleted:
                return Response(
                    {"message": "User is already active."},
                    status=status.HTTP_200_OK
                )

            user.status = 'Active'
            user.is_deleted = False

            user.save(update_fields=[
                'status',
                'is_deleted',
                'updated_at'
            ])

            return Response(
                {
                    "message": "User restored successfully.",
                    "id": user.id,
                    "status": user.status
                },
                status=status.HTTP_200_OK
            )

        query_serializer = RestoreIDsSerializer(data=request.data)

        if not query_serializer.is_valid():
            return Response(
                {"error": "Valid User IDs list is required."},
                status=status.HTTP_400_BAD_REQUEST
            )

        user_ids = query_serializer.validated_data['ids']

        users = User.objects.filter(
            id__in=user_ids
        ).filter(
            Q(status='Inactive') | Q(is_deleted=True)
        )

        if not users.exists():
            return Response(
                {"error": "No inactive users found for the provided IDs."},
                status=status.HTTP_404_NOT_FOUND
            )

        restored_count = users.update(
            status='Active',
            is_deleted=False
        )

        return Response(
            {
                "message": "Users restored successfully.",
                "restored_count": restored_count
            },
            status=status.HTTP_200_OK
        )

# 19. Restore Inactive Clients API
class ClientRestoreAPIView(APIView):

    renderer_classes = [JSONRenderer]
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def post(self, request, pk=None):

        if pk is not None:

            client = Client.objects.filter(pk=pk).first()

            if client is None:
                return Response(
                    {"error": "Client not found."},
                    status=status.HTTP_404_NOT_FOUND
                )

            if client.status == 'Active':
                return Response(
                    {"message": "Client is already active."},
                    status=status.HTTP_200_OK
                )

            client.status = 'Active'
            client.save(update_fields=['status'])

            return Response(
                {
                    "message": "Client restored successfully.",
                    "id": client.id,
                    "status": client.status
                },
                status=status.HTTP_200_OK
            )

        query_serializer = RestoreIDsSerializer(data=request.data)

        if not query_serializer.is_valid():
            return Response(
                {"error": "Valid Client IDs list is required."},
                status=status.HTTP_400_BAD_REQUEST
            )

        client_ids = query_serializer.validated_data['ids']

        clients = Client.objects.filter(
            id__in=client_ids,
            status='Inactive'
        )

        if not clients.exists():
            return Response(
                {"error": "No inactive clients found for the provided IDs."},
                status=status.HTTP_404_NOT_FOUND
            )

        restored_count = clients.update(status='Active')

        return Response(
            {
                "message": "Clients restored successfully.",
                "restored_count": restored_count
            },
            status=status.HTTP_200_OK
        )

# 20. Restore Inactive Projects API
class ProjectRestoreAPIView(APIView):

    renderer_classes = [JSONRenderer]
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def post(self, request):

        query_serializer = RestoreIDsSerializer(data=request.data)

        if not query_serializer.is_valid():
            return Response(
                {"error": "Valid Project IDs list is required."},
                status=status.HTTP_400_BAD_REQUEST
            )

        project_ids = query_serializer.validated_data['ids']

        projects = Project.objects.filter(
            id__in=project_ids,
            is_deleted=True
        )

        if not projects.exists():
            return Response(
                {"error": "No deleted projects found for the provided IDs."},
                status=status.HTTP_404_NOT_FOUND
            )

        restored_count = projects.update(
            status='Active',
            is_deleted=False
        )

        return Response(
            {
                "message": "Projects restored successfully.",
                "restored_count": restored_count
            },
            status=status.HTTP_200_OK
        )

# 21 Project Task List, Search, Filter and Create API
class ProjectTaskListCreateAPIView(APIView):

    renderer_classes = [JSONRenderer]
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]
    serializer_class = ProjectTaskSerializer

    def has_task_permission(self, user, codename):

        profile = getattr(user, 'profile', None)

        if not profile:
            return False

        return profile.permissions.filter(
            codename=codename,
            content_type__app_label='users'
        ).exists()

    def get(self, request):

        tasks = ProjectTask.objects.filter(
            is_deleted=False
        ).select_related(
            'project', 'created_by', 'modified_by'
        ).prefetch_related(
            'developers',
            'team_leader'
        ).order_by('id')

        user = request.user
        role = user.profile.name if user.profile else ''

        # Dynamic view permission
        if role != 'Super Admin':

            if not self.has_task_permission(user, 'view_projecttask'):
                return Response(
                    {
                        'error': 'You do not have permission.'
                    },
                    status=status.HTTP_403_FORBIDDEN
                )

        if role == 'Super Admin':
            pass

        elif role == 'Admin':
            pass

        elif role == 'Manager':
            tasks = tasks.filter(
                project__assigned_manager=user
            )

        elif role == 'Developer':
            tasks = tasks.filter(
                developers=user
            )

        elif role == 'Team Leader':
            tasks = tasks.filter(
                Q(team_leader=user) |
                Q(created_by=user)
            ).distinct()

        else:
            return Response(
                {
                    'error': 'You do not have permission.'
                },
                status=status.HTTP_403_FORBIDDEN
            )

        search = request.query_params.get('search', '').strip()

        if search:
            tasks = tasks.filter(
                Q(task_title__icontains=search)
            )

        query_serializer = ProjectTaskListQuerySerializer(
            data=request.query_params
        )

        if not query_serializer.is_valid():
            errors = query_serializer.errors

            if 'project_id' in errors:
                return Response(
                    {'error': 'Invalid project_id.'},
                    status=status.HTTP_400_BAD_REQUEST
                )

            if 'developer_id' in errors:
                return Response(
                    {'error': 'Invalid developer_id.'},
                    status=status.HTTP_400_BAD_REQUEST
                )

            error = next(iter(errors.values()))[0]

            return Response(
                {'error': str(error)},
                status=status.HTTP_400_BAD_REQUEST
            )

        project_id = query_serializer.validated_data.get(
            'project_id', ''
        )

        if project_id:
            tasks = tasks.filter(project_id=int(project_id))

        task_status = request.query_params.get(
            'task_status', ''
        ).strip()

        if task_status:
            tasks = tasks.filter(
                task_status__iexact=task_status
            )

        developer_id = query_serializer.validated_data.get(
            'developer_id', ''
        )

        if developer_id:
            tasks = tasks.filter(
                developers__id=int(developer_id)
            )

        if not tasks.exists():
            return Response(
                {
                    'message': 'No tasks found.'
                },
                status=status.HTTP_200_OK
            )

        paginator = ClientPagination()

        paginated_tasks = paginator.paginate_queryset(tasks, request)

        serializer = ProjectTaskSerializer(
            paginated_tasks,
            many=True,
            context={'request': request}
        )

        return paginator.get_paginated_response(serializer.data)
    
    def post(self, request):

        user = request.user
        role = user.profile.name if user.profile else ''

        allowed_roles = [
            'Super Admin',
            'Admin',
            'Manager',
            'Team Leader',
            'Developer'
        ]

        if role not in allowed_roles:
            return Response(
                {
                    'error': 'You do not have permission.'
                },
                status=status.HTTP_403_FORBIDDEN
            )

        # Dynamic add permission
        if role != 'Super Admin':

            if not self.has_task_permission(user, 'add_projecttask'):
                return Response(
                    {
                        'error': 'You do not have permission to create tasks.'
                    },
                    status=status.HTTP_403_FORBIDDEN
                )

        serializer = ProjectTaskSerializer(
            data=request.data,
            context={'request': request}
        )

        serializer.is_valid(raise_exception=True)

        project = serializer.validated_data.get('project')

        # Existing Manager assigned-project restriction
        if role == 'Manager':

            if project.assigned_manager_id != user.id:
                return Response(
                    {
                        'error': 'You can create tasks only in your assigned projects.'
                    },
                    status=status.HTTP_403_FORBIDDEN
                )

        task = serializer.save(
            created_by=request.user,
            modified_by=None
        )

        response_serializer = ProjectTaskSerializer(
            task,
            context={
                'request': request,
                'is_create_response': True
            }
        )

        return Response(
            response_serializer.data,
            status=status.HTTP_201_CREATED
        )

    
    # PUT - Full Update / Restricted Update / Soft Delete
    def put(self, request, pk=None):

        if pk is None:
            return Response(
                {
                    'error': 'Method not allowed.'
                },
                status=status.HTTP_405_METHOD_NOT_ALLOWED
            )

        return self.update_task(
            request,
            pk,
            partial=False
        )

    # PATCH - Partial Update / Restricted Update / Soft Delete
    def patch(self, request, pk=None):

        if pk is None:
            return Response(
                {
                    'error': 'Method not allowed.'
                },
                status=status.HTTP_405_METHOD_NOT_ALLOWED
            )

        return self.update_task(
            request,
            pk,
            partial=True
        )

    # Common Update Logic
    def update_task(self, request, pk, partial=False):

        user = request.user
        role = user.profile.name if user.profile else ''

        allowed_roles = [
            'Super Admin',
            'Admin',
            'Manager',
            'Team Leader',
            'Developer'
        ]

        if role not in allowed_roles:
            return Response(
                {
                    'error': 'You do not have permission to update this Task.'
                },
                status=status.HTTP_403_FORBIDDEN
            )

        action = request.data.get('action')
        action = action.strip().lower() if isinstance(action, str) else action

        # Dynamic change permission
        if role != 'Super Admin' and action != 'delete':

            if not self.has_task_permission(user, 'change_projecttask'):
                return Response(
                    {
                        'error': 'You do not have permission to update this Task.'
                    },
                    status=status.HTTP_403_FORBIDDEN
                )

        task = ProjectTask.objects.filter(
            id=pk,
            is_deleted=False
        ).select_related(
            'project',
            'created_by',
            'modified_by'
        ).first()

        if not task:
            return Response(
                {
                    'message': 'Task does not exist.'
                },
                status=status.HTTP_404_NOT_FOUND
            )

        creator_role = ''

        if task.created_by and task.created_by.profile:
            creator_role = task.created_by.profile.name

        # Existing full access workflow
        full_access = False

        if role == 'Super Admin':
            full_access = True

        elif role == 'Admin':

            if creator_role != 'Super Admin':
                full_access = True

        elif role == 'Manager':

            if task.project.assigned_manager_id != user.id:
                return Response(
                    {
                        'error': 'You can update tasks only in your assigned projects.'
                    },
                    status=status.HTTP_403_FORBIDDEN
                )

            if creator_role in ['Manager', 'Team Leader']:
                full_access = True

        elif role == 'Team Leader':

            if (
                not task.team_leader.filter(id=user.id).exists()
                and task.created_by_id != user.id
            ):
                return Response(
                    {
                        'error': 'You do not have permission to update this Task.'
                    },
                    status=status.HTTP_403_FORBIDDEN
                )

            if creator_role == 'Team Leader':

                if task.created_by_id == user.id:
                    full_access = True

                else:
                    return Response(
                        {
                            'error': 'You can update only your own created Tasks.'
                        },
                        status=status.HTTP_403_FORBIDDEN
                    )

        elif role == 'Developer':

            if not task.developers.filter(id=user.id).exists():
                return Response(
                    {
                        'error': 'You do not have permission to update this Task.'
                    },
                    status=status.HTTP_403_FORBIDDEN
                )

        # Existing Developer and restricted-role deletion restriction
        if action == 'delete' and not full_access:
            return Response(
                {
                    'error': 'You do not have permission to delete this Task.'
                },
                status=status.HTTP_403_FORBIDDEN
            )

        # Dynamic delete permission for Admin, Manager and TL
        if action == 'delete' and role != 'Super Admin':

            if role not in ['Admin', 'Manager', 'Team Leader']:
                return Response(
                    {
                        'error': 'You do not have permission to delete this Task.'
                    },
                    status=status.HTTP_403_FORBIDDEN
                )

            if not self.has_task_permission(user, 'delete_projecttask'):
                return Response(
                    {
                        'error': 'You do not have permission to delete this Task.'
                    },
                    status=status.HTTP_403_FORBIDDEN
                )

        # Existing allowed update fields
        if full_access:

            partial_update = partial or action == 'delete'

        else:

            partial_update = True

            if role == 'Developer':
                allowed_fields = {'task_status'}
                error_message = 'Developers can update only task status.'

            else:
                allowed_fields = {'task_status', 'description'}
                error_message = 'You can update only task status and description for this Task.'

            provided_fields = set(request.data.keys())
            provided_fields.discard('action')

            invalid_fields = provided_fields - allowed_fields

            if invalid_fields:
                return Response(
                    {
                        'error': error_message,
                        'invalid_fields': sorted(invalid_fields)
                    },
                    status=status.HTTP_400_BAD_REQUEST
                )

        # Validate request payload
        serializer = self.serializer_class(
            task,
            data=request.data,
            partial=partial_update,
            context={'request': request}
        )

        serializer.is_valid(raise_exception=True)

        # Existing soft delete workflow
        if serializer.validated_data.get('action') == 'delete':

            with transaction.atomic():

                task.is_deleted = True
                task.modified_by = user

                task.save(
                    update_fields=[
                        'is_deleted',
                        'modified_by',
                        'updated_at'
                    ]
                )

                ProjectSubTask.objects.filter(
                    task=task,
                    is_deleted=False
                ).update(
                    is_deleted=True,
                    modified_by=user,
                    updated_at=timezone.now()
                )

            return Response(
                {
                    'message': 'Task deleted successfully.'
                },
                status=status.HTTP_200_OK
            )

        # Existing already-updated check
        has_changes = False

        for field, value in serializer.validated_data.items():

            if field == 'action':
                continue

            if field in ['developers', 'team_leader']:

                existing_ids = set(
                    getattr(task, field).values_list(
                        'id',
                        flat=True
                    )
                )

                if value is None:
                    new_ids = set()

                elif hasattr(value, 'id'):
                    new_ids = {value.id}

                else:
                    new_ids = set(
                        item.id for item in value
                    )

                if existing_ids != new_ids:
                    has_changes = True
                    break

            elif field == 'project':

                if task.project_id != value.id:
                    has_changes = True
                    break

            else:

                if getattr(task, field) != value:
                    has_changes = True
                    break

        if not has_changes:
            return Response(
                {
                    'message': 'Task is already updated with the provided details.'
                },
                status=status.HTTP_200_OK
            )

        # Existing normal update
        updated_task = serializer.save(
            modified_by=user
        )

        response_serializer = self.serializer_class(
            updated_task,
            context={'request': request}
        )

        return Response(
            {
                'message': 'Task updated successfully.',
                'data': response_serializer.data
            },
            status=status.HTTP_200_OK
        )


# 22. ProjectSubTaskListCreateAPIView
class ProjectSubTaskListCreateAPIView(APIView):

    renderer_classes = [JSONRenderer]
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    serializer_class = ProjectSubTaskSerializer

    # Dynamic Profile Permission
    def has_subtask_permission(self, user, codename):

        profile = getattr(user, 'profile', None)

        if not profile:
            return False

        # Super Admin and Admin existing bypass
        if profile.name in ['Super Admin', 'Admin']:
            return True

        return profile.permissions.filter(
            codename=codename,
            content_type__app_label='users'
        ).exists()

    def get_queryset(self, request):

        user = request.user
        profile = getattr(user, 'profile', None)
        role = profile.name if profile else ''

        sub_tasks = ProjectSubTask.objects.filter(
            is_deleted=False,
            task__is_deleted=False
        ).select_related(
            'task',
            'task__project',
            'developer',
            'comment',
            'created_by',
            'created_by__profile',
            'modified_by'
        ).order_by('id')

        if role == 'Super Admin':
            pass

        elif role == 'Admin':
            sub_tasks = sub_tasks.exclude(
                created_by__profile__name__iexact='Super Admin'
            )

        elif role == 'Manager':
            sub_tasks = sub_tasks.filter(
                task__project__assigned_manager=user
            ).distinct()

        elif role == 'Team Leader':
            sub_tasks = sub_tasks.filter(
                task__team_leader=user
            ).distinct()

        elif role == 'Developer':
            # Assigned SubTasks + SubTasks created by Developer
            sub_tasks = sub_tasks.filter(
                Q(developer=user) |
                Q(created_by=user)
            ).distinct()

        else:
            return None

        return sub_tasks

    def get_object(self, request, pk):

        sub_tasks = self.get_queryset(request)

        if sub_tasks is None:
            return None

        return sub_tasks.filter(pk=pk).first()

    # Common Update Permission
    def check_update_permission(self, request, sub_task, data):

        user = request.user
        profile = getattr(user, 'profile', None)
        role = profile.name if profile else ''

        creator_profile = (
            sub_task.created_by.profile
            if sub_task.created_by else None
        )

        creator_role = (
            creator_profile.name
            if creator_profile else ''
        )

        if role == 'Super Admin':
            return True, None

        elif role == 'Admin':

            if creator_role == 'Super Admin':
                return False, (
                    'You cannot update Super Admin-created SubTasks.'
                )

            return True, None

        elif role == 'Manager':

    # Manager can fully update own-created SubTasks
            if sub_task.created_by_id == user.id:
                return True, None

            # Manager can update only Task Status
            # of other SubTasks in assigned Projects
            if sub_task.task.project.assigned_manager_id != user.id:
                return False, (
                    'You can update SubTasks only in your assigned projects.'
                )

            allowed_fields = {'task_status'}

            if not set(data.keys()).issubset(allowed_fields):
                return False, (
                    'You can update only Task Status of this SubTask.'
                )

            return True, None

        elif role == 'Team Leader':

            if sub_task.created_by_id == user.id:
                return True, None

            return False, (
                'You can update only SubTasks created by you.'
            )

        elif role == 'Developer':

            # Developer can fully update own-created SubTasks
            if sub_task.created_by_id == user.id:
                return True, None

            # Existing assigned SubTask status-only update
            if sub_task.developer_id != user.id:
                return False, (
                    'You can update only SubTasks assigned to you.'
                )

            allowed_fields = {'task_status'}

            if not set(data.keys()).issubset(allowed_fields):
                return False, (
                    'You can update only Task Status of your assigned SubTask.'
                )

            return True, None

        return False, 'You do not have permission to update this SubTask.'

    # GET - List all SubTasks
    def get(self, request, pk=None):

        profile = getattr(request.user, 'profile', None)
        role = profile.name if profile else ''

        if not self.has_subtask_permission(
            request.user,
            'view_projectsubtask'
        ):
            return Response(
                {'message': 'You do not have permission to view SubTasks.'},
                status=status.HTTP_403_FORBIDDEN
            )

        sub_tasks = self.get_queryset(request)

        if sub_tasks is None:
            return Response(
                {'message': 'You do not have permission to view SubTasks.'},
                status=status.HTTP_403_FORBIDDEN
            )

        if pk is not None:

            sub_task = sub_tasks.filter(pk=pk).first()

            if not sub_task:
                return Response(
                    {'message': 'SubTask does not exist.'},
                    status=status.HTTP_404_NOT_FOUND
                )

            serializer = self.serializer_class(
                sub_task,
                context={'request': request}
            )

            return Response(
                serializer.data,
                status=status.HTTP_200_OK
            )

        # Query parameter filters
        task_id = request.query_params.get('task_id')
        developer_id = request.query_params.get('developer_id')
        task_status = request.query_params.get('task_status')
        search = request.query_params.get('search')

        if task_id:
            sub_tasks = sub_tasks.filter(task_id=task_id)

        if developer_id:
            sub_tasks = sub_tasks.filter(developer_id=developer_id)

        if task_status:
            sub_tasks = sub_tasks.filter(
                task_status__iexact=task_status
            )

        if search:
            sub_tasks = sub_tasks.filter(
                sub_task_title__icontains=search
            )

        if not sub_tasks.exists():

            if role == 'Developer':
                return Response(
                    {'message': 'No SubTasks assigned to you.'},
                    status=status.HTTP_200_OK
                )

            return Response(
                {'message': 'No SubTasks found.'},
                status=status.HTTP_200_OK
            )

        paginator = ClientPagination()

        paginated_sub_tasks = paginator.paginate_queryset(
            sub_tasks,
            request
        )

        serializer = self.serializer_class(
            paginated_sub_tasks,
            many=True,
            context={'request': request}
        )

        return paginator.get_paginated_response(serializer.data)

    # POST - Create SubTask
    def post(self, request, pk=None):

        if pk is not None:
            return Response(
                {'message': 'Method not allowed on detail URL.'},
                status=status.HTTP_405_METHOD_NOT_ALLOWED
            )

        profile = getattr(request.user, 'profile', None)
        role = profile.name if profile else ''

        if role not in [
            'Super Admin',
            'Admin',
            'Manager',
            'Team Leader',
            'Developer'
        ]:
            return Response(
                {'message': 'You do not have permission to create SubTasks.'},
                status=status.HTTP_403_FORBIDDEN
            )

        if not self.has_subtask_permission(
            request.user,
            'add_projectsubtask'
        ):
            return Response(
                {'message': 'You do not have permission to create SubTasks.'},
                status=status.HTTP_403_FORBIDDEN
            )

        serializer = self.serializer_class(
            data=request.data,
            context={'request': request}
        )

        serializer.is_valid(raise_exception=True)

        sub_task = serializer.save(
            created_by=request.user,
            modified_by=None
        )

        response_serializer = self.serializer_class(
            sub_task,
            context={'request': request}
        )

        return Response(
            {
                'message': 'SubTask created successfully.',
                'data': response_serializer.data
            },
            status=status.HTTP_201_CREATED
        )

    # PUT - Full Update / Soft Delete SubTask
    # PUT - Full Update / Soft Delete SubTask
    def put(self, request, pk=None):

        if pk is None:
            return Response(
                {'message': 'PUT method is not allowed on this URL.'},
                status=status.HTTP_405_METHOD_NOT_ALLOWED
            )

        sub_task = ProjectSubTask.objects.filter(
            pk=pk,
            is_deleted=False,
            task__is_deleted=False
        ).select_related(
            'created_by',
            'created_by__profile',
            'task',
            'task__project'
        ).first()

        if not sub_task:
            return Response(
                {'message': 'SubTask does not exist.'},
                status=status.HTTP_404_NOT_FOUND
            )

        profile = getattr(request.user, 'profile', None)
        role = profile.name if profile else ''

        # Soft Delete SubTask
        if request.data.get('action', '').strip().lower() == 'delete':

            if role not in [
                'Super Admin',
                'Admin',
                'Manager',
                'Team Leader',
                'Developer'
            ]:
                return Response(
                    {'message': 'You do not have permission to delete this SubTask.'},
                    status=status.HTTP_403_FORBIDDEN
                )

            if not self.has_subtask_permission(
                request.user,
                'delete_projectsubtask'
            ):
                return Response(
                    {'message': 'You do not have permission to delete this SubTask.'},
                    status=status.HTTP_403_FORBIDDEN
                )

            creator_profile = (
                sub_task.created_by.profile
                if sub_task.created_by else None
            )

            creator_role = (
                creator_profile.name
                if creator_profile else ''
            )

            if role == 'Admin' and creator_role == 'Super Admin':
                return Response(
                    {'message': 'You cannot delete Super Admin-created SubTasks.'},
                    status=status.HTTP_403_FORBIDDEN
                )

            if role == 'Manager' and creator_role in [
                'Super Admin',
                'Admin'
            ]:
                return Response(
                    {'message': 'You cannot delete Admin or Super Admin-created SubTasks.'},
                    status=status.HTTP_403_FORBIDDEN
                )

            if role == 'Team Leader' and sub_task.created_by_id != request.user.id:
                return Response(
                    {'message': 'You can delete only SubTasks created by you.'},
                    status=status.HTTP_403_FORBIDDEN
                )

            if role == 'Developer' and sub_task.created_by_id != request.user.id:
                return Response(
                    {'message': 'You can delete only SubTasks created by you.'},
                    status=status.HTTP_403_FORBIDDEN
                )

            serializer = self.serializer_class(
                sub_task,
                data=request.data,
                partial=True,
                context={'request': request}
            )

            serializer.is_valid(raise_exception=True)

            sub_task.is_deleted = True
            sub_task.modified_by = request.user

            sub_task.save(
                update_fields=['is_deleted', 'modified_by', 'updated_at']
            )

            return Response(
                {'message': 'SubTask deleted successfully.'},
                status=status.HTTP_200_OK
            )

        # Dynamic change permission
        if not self.has_subtask_permission(
            request.user,
            'change_projectsubtask'
        ):
            return Response(
                {'message': 'You do not have permission to update this SubTask.'},
                status=status.HTTP_403_FORBIDDEN
            )

        allowed, error_message = self.check_update_permission(
            request,
            sub_task,
            request.data
        )

        if not allowed:
            return Response(
                {'message': error_message},
                status=status.HTTP_403_FORBIDDEN
            )

        serializer = self.serializer_class(
            sub_task,
            data=request.data,
            partial=False,
            context={'request': request}
        )

        serializer.is_valid(raise_exception=True)

        updated_sub_task = serializer.save(
            modified_by=request.user
        )

        response_serializer = self.serializer_class(
            updated_sub_task,
            context={'request': request}
        )

        return Response(
            {
                'message': 'SubTask updated successfully.',
                'data': response_serializer.data
            },
            status=status.HTTP_200_OK
        )

    # PATCH - Partial Update SubTask
    def patch(self, request, pk=None):

        if pk is None:
            return Response(
                {'message': 'PATCH method is not allowed on this URL.'},
                status=status.HTTP_405_METHOD_NOT_ALLOWED
            )

        sub_task = ProjectSubTask.objects.filter(
            pk=pk,
            is_deleted=False,
            task__is_deleted=False
        ).select_related(
            'created_by',
            'created_by__profile',
            'task',
            'task__project'
        ).first()

        if not sub_task:
            return Response(
                {'message': 'SubTask does not exist.'},
                status=status.HTTP_404_NOT_FOUND
            )

        if not self.has_subtask_permission(
            request.user,
            'change_projectsubtask'
        ):
            return Response(
                {'message': 'You do not have permission to update this SubTask.'},
                status=status.HTTP_403_FORBIDDEN
            )

        allowed, error_message = self.check_update_permission(
            request,
            sub_task,
            request.data
        )

        if not allowed:
            return Response(
                {'message': error_message},
                status=status.HTTP_403_FORBIDDEN
            )

        serializer = self.serializer_class(
            sub_task,
            data=request.data,
            partial=True,
            context={'request': request}
        )

        serializer.is_valid(raise_exception=True)

        updated_sub_task = serializer.save(
            modified_by=request.user
        )

        response_serializer = self.serializer_class(
            updated_sub_task,
            context={'request': request}
        )

        return Response(
            {
                'message': 'SubTask updated successfully.',
                'data': response_serializer.data
            },
            status=status.HTTP_200_OK
        )

# 23. Project Task Detail API
class ProjectTaskDetailAPIView(APIView):

    renderer_classes = [JSONRenderer]
    parser_classes = [JSONParser, MultiPartParser, FormParser]
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]
    serializer_class = ProjectTaskSerializer

    def has_task_permission(self, user, codename):

        profile = getattr(user, 'profile', None)

        if not profile:
            return False

        return profile.permissions.filter(
            codename=codename,
            content_type__app_label='users'
        ).exists()

    def get_user_tasks(self, request):

        tasks = ProjectTask.objects.filter(
            is_deleted=False
        ).select_related(
            'project', 'created_by', 'modified_by'
        ).prefetch_related(
            'developers', 'team_leader'
        )

        user = request.user
        role = user.profile.name if user.profile else ''

        if role == 'Super Admin':
            pass

        elif role == 'Admin':
            tasks = tasks.exclude(
                created_by__profile__name__iexact='Super Admin'
            )

        elif role == 'Manager':
            tasks = tasks.filter(
                project__assigned_manager=user
            )

        elif role == 'Developer':
            tasks = tasks.filter(
                developers=user
            )

        elif role == 'Team Leader':
            tasks = tasks.filter(
                Q(team_leader=user) | Q(created_by=user)
            )

        else:
            tasks = tasks.none()

        return tasks.distinct()

    def get_editable_task(self, request, pk):

        user = request.user
        role = user.profile.name if user.profile else ''

        task = get_object_or_404(
            ProjectTask.objects.select_related(
                'project', 'created_by'
            ).prefetch_related(
                'team_leader', 'developers'
            ).filter(
                is_deleted=False
            ),
            pk=pk
        )

        if role == 'Super Admin':
            return task

        if role == 'Admin':
            return task

        if role == 'Manager':

            if task.project.assigned_manager_id == user.id:
                return task

            return None

        if role == 'Team Leader':

            # Team Leader can update only own-created tasks
            if task.created_by_id == user.id:
                return task

            return None

        if role == 'Developer':

            if task.developers.filter(id=user.id).exists():
                return task

            return None

        return None

    def can_delete_task(self, task, user, role):

        if role == 'Super Admin':
            return True

        if role == 'Admin':

            if (
                task.created_by
                and task.created_by.profile
                and task.created_by.profile.name.lower() == 'super admin'
            ):
                return False

            return True

        if role == 'Manager':

            return (
                task.project.assigned_manager_id == user.id
                and task.created_by_id == user.id
            )

        if role == 'Team Leader':
            return task.created_by_id == user.id

        if role == 'Developer':
            return task.created_by_id == user.id

        return False

    def is_task_already_updated(self, task, validated_data):

        if not validated_data:
            return False

        for field, new_value in validated_data.items():

            if field == 'action':
                continue

            if field in ['developers', 'team_leader']:

                current_ids = set(
                    getattr(task, field).values_list(
                        'id',
                        flat=True
                    )
                )

                if new_value is None:
                    new_ids = set()

                elif isinstance(new_value, (list, tuple, set)):
                    new_ids = {
                        item.id for item in new_value
                    }

                else:
                    new_ids = {new_value.id}

                if current_ids != new_ids:
                    return False

            elif field == 'project':

                if task.project_id != new_value.id:
                    return False

            else:

                current_value = getattr(task, field)

                if current_value != new_value:
                    return False

        return True

    def upload_task_attachments(self, request, task):

        user = request.user
        role = user.profile.name if user.profile else ''

        if role == 'Developer':

            if not task.developers.filter(id=user.id).exists():
                return Response(
                    {
                        'error': 'You can upload attachments only to tasks assigned to you.'
                    },
                    status=status.HTTP_403_FORBIDDEN
                )

        elif role == 'Team Leader':

            if not task.team_leader.filter(id=user.id).exists():
                return Response(
                    {
                        'error': 'You can upload attachments only to tasks assigned to you.'
                    },
                    status=status.HTTP_403_FORBIDDEN
                )

        else:

            return Response(
                {
                    'error': 'You do not have permission.'
                },
                status=status.HTTP_403_FORBIDDEN
            )

        files = request.FILES.getlist('attachments')

        if not files:
            files = request.FILES.getlist('attachment')

        if not files:
            files = request.FILES.getlist('file')

        if not files:
            return Response(
                {
                    'error': 'Please upload at least one attachment.'
                },
                status=status.HTTP_400_BAD_REQUEST
            )

        attachments = []

        for file in files:

            attachment = ProjectAttachment.objects.create(
                project=task.project,
                task=task,
                attachment=file,
                uploaded_by=user
            )

            attachments.append(attachment)

        serializer = ProjectAttachmentSerializer(
            attachments,
            many=True,
            context={'request': request}
        )

        return Response(
            {
                'message': 'Task attachments uploaded successfully.',
                'attachments': serializer.data
            },
            status=status.HTTP_201_CREATED
        )

    def get(self, request, pk):

        user = request.user
        role = user.profile.name if user.profile else ''

        if role not in [
            'Super Admin',
            'Admin',
            'Manager',
            'Team Leader',
            'Developer'
        ]:
            return Response(
                {
                    'error': 'You do not have permission.'
                },
                status=status.HTTP_403_FORBIDDEN
            )

        # DYNAMIC VIEW PERMISSION
        if role != 'Super Admin':

            if not self.has_task_permission(
                user,
                'view_projecttask'
            ):
                return Response(
                    {
                        'error': 'You do not have permission.'
                    },
                    status=status.HTTP_403_FORBIDDEN
                )

        task = get_object_or_404(
            self.get_user_tasks(request),
            pk=pk
        )

        serializer = ProjectTaskSerializer(
            task,
            context={'request': request}
        )

        return Response(serializer.data)

    def post(self, request, pk):

        return Response(
            {
                'error': 'POST method is not allowed.'
            },
            status=status.HTTP_405_METHOD_NOT_ALLOWED
        )

    def update_task(self, request, pk, partial=False):

        user = request.user
        role = user.profile.name if user.profile else ''

        # DYNAMIC CHANGE PERMISSION
        if role != 'Super Admin':

            if not self.has_task_permission(
                user,
                'change_projecttask'
            ):
                return Response(
                    {
                        'error': 'You do not have permission to update this Task.'
                    },
                    status=status.HTTP_403_FORBIDDEN
                )

        # ATTACHMENT UPLOAD
        if request.FILES:

            if role in ['Developer', 'Team Leader']:

                task = get_object_or_404(
                    ProjectTask.objects.filter(
                        is_deleted=False
                    ).prefetch_related(
                        'developers', 'team_leader'
                    ),
                    pk=pk
                )

                return self.upload_task_attachments(request, task)

            return Response(
                {
                    'error': 'You do not have permission.'
                },
                status=status.HTTP_403_FORBIDDEN
            )

        # GET EDITABLE TASK
        task = self.get_editable_task(request, pk)

        if not task:
            return Response(
                {
                    'error': 'You do not have permission.'
                },
                status=status.HTTP_403_FORBIDDEN
            )

        creator_role = ''

        if task.created_by and task.created_by.profile:
            creator_role = task.created_by.profile.name

        creator_role = creator_role.strip().lower()

        # FIELD-LEVEL PERMISSIONS
        allowed_fields = None

        if role == 'Super Admin':

            allowed_fields = None

        elif role == 'Admin':

            if creator_role == 'super admin':

                allowed_fields = {
                    'description',
                    'task_status'
                }

            else:

                allowed_fields = None

        elif role == 'Manager':

            if creator_role in ['manager', 'team leader']:

                allowed_fields = None

            else:

                allowed_fields = {
                    'description',
                    'task_status'
                }

        elif role == 'Team Leader':

            if task.created_by_id == user.id:

                allowed_fields = None

            else:

                return Response(
                    {
                        'error': 'You do not have permission.'
                    },
                    status=status.HTTP_403_FORBIDDEN
                )

        elif role == 'Developer':

            allowed_fields = {
                'task_status'
            }

        else:

            return Response(
                {
                    'error': 'You do not have permission.'
                },
                status=status.HTTP_403_FORBIDDEN
            )

        # CHECK RESTRICTED FIELDS
        if allowed_fields is not None:

            incoming_fields = set(request.data.keys())

            incoming_fields.discard('action')

            invalid_fields = incoming_fields - allowed_fields

            if invalid_fields:

                return Response(
                    {
                        'error': 'You do not have permission.'
                    },
                    status=status.HTTP_403_FORBIDDEN
                )

        # VALIDATE SERIALIZER
        serializer = ProjectTaskSerializer(
            task,
            data=request.data,
            partial=partial or allowed_fields is not None,
            context={'request': request}
        )

        serializer.is_valid(raise_exception=True)

        project = serializer.validated_data.get(
            'project',
            task.project
        )

        if role == 'Manager':

            if project.assigned_manager_id != user.id:

                return Response(
                    {
                        'error': 'You can update tasks only in your assigned projects.'
                    },
                    status=status.HTTP_403_FORBIDDEN
                )

        # DUPLICATE UPDATE CHECK
        if self.is_task_already_updated(
            task,
            serializer.validated_data
        ):

            return Response(
                {
                    'message': 'Task is already updated with the provided details.'
                },
                status=status.HTTP_200_OK
            )

        task = serializer.save(modified_by=user)

        return Response(
            ProjectTaskSerializer(
                task,
                context={'request': request}
            ).data,
            status=status.HTTP_200_OK
        )

    def put(self, request, pk):

        user = request.user
        role = user.profile.name if user.profile else ''

        # SOFT DELETE TASK AND ITS SUBTASKS
        if request.data.get('action') == 'delete':

            # DYNAMIC DELETE PERMISSION
            if role != 'Super Admin':

                if role not in [
                    'Admin',
                    'Manager',
                    'Team Leader',
                    'Developer'
                ]:
                    return Response(
                        {
                            'error': 'You do not have permission to delete this Task.'
                        },
                        status=status.HTTP_403_FORBIDDEN
                    )

                if not self.has_task_permission(
                    user,
                    'delete_projecttask'
                ):
                    return Response(
                        {
                            'error': 'You do not have permission to delete this Task.'
                        },
                        status=status.HTTP_403_FORBIDDEN
                    )

            task = get_object_or_404(
                ProjectTask.objects.select_related(
                    'project', 'created_by'
                ).filter(
                    is_deleted=False
                ),
                pk=pk
            )

            if not self.can_delete_task(task, user, role):

                return Response(
                    {
                        'error': 'You do not have permission.'
                    },
                    status=status.HTTP_403_FORBIDDEN
                )

            with transaction.atomic():

                task.is_deleted = True
                task.modified_by = user

                task.save(
                    update_fields=[
                        'is_deleted',
                        'modified_by',
                        'updated_at'
                    ]
                )

                ProjectSubTask.objects.filter(
                    task=task,
                    is_deleted=False
                ).update(
                    is_deleted=True,
                    modified_by=user,
                    updated_at=timezone.now()
                )

            return Response(
                {
                    'message': 'Project task deleted successfully.'
                },
                status=status.HTTP_200_OK
            )

        return self.update_task(
            request,
            pk,
            partial=False
        )

    def patch(self, request, pk):

        return self.update_task(
            request,
            pk,
            partial=True
        )

# 24. Task Comment List and Create API
class TaskCommentListCreateAPIView(APIView):

    renderer_classes = [JSONRenderer]
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]
    serializer_class = TaskCommentSerializer

    def get(self, request):

        user = request.user
        role = user.profile.name if user.profile else ''

        if role == 'Client':
            return Response(
                {
                    "success": False,
                    "message": "You do not have permission.",
                    "errors": {}
                },
                status=status.HTTP_403_FORBIDDEN
            )

        comments = TaskComment.objects.select_related(
            'task', 'user', 'task__project'
        ).order_by('id')

        accessible_tasks = ProjectTask.objects.all()


        query_serializer = TaskCommentListQuerySerializer(
            data=request.query_params
        )

        if not query_serializer.is_valid():
            return Response(
                {'error': 'Invalid task_id.'},
                status=status.HTTP_400_BAD_REQUEST
            )

        task_id = query_serializer.validated_data.get('task_id', '')

        if task_id:

            task = ProjectTask.objects.filter(
                pk=int(task_id)
            ).first()

            if not task:
                return Response(
                    {
                        "success": False,
                        "message": "Task not found.",
                        "errors": {}
                    },
                    status=status.HTTP_404_NOT_FOUND
                )

            if not accessible_tasks.filter(
                pk=int(task_id)
            ).exists():
                return Response(
                    {
                        "success": False,
                        "message": "You do not have permission.",
                        "errors": {}
                    },
                    status=status.HTTP_403_FORBIDDEN
                )

            comments = comments.filter(task_id=int(task_id))

        else:

            comments = comments.filter(
                task__in=accessible_tasks
            )

        paginator = ClientPagination()
        paginated_comments = paginator.paginate_queryset(
            comments.distinct(), request
        )

        serializer = TaskCommentSerializer(
            paginated_comments,
            many=True,
            context={'request': request}
        )

        return paginator.get_paginated_response(serializer.data)

    def post(self, request):

        user = request.user
        role = user.profile.name if user.profile else ''

        if role == 'Client':
            return Response(
                {
                    "success": False,
                    "message": "You do not have permission.",
                    "errors": {}
                },
                status=status.HTTP_403_FORBIDDEN
            )

        serializer = TaskCommentSerializer(
            data=request.data,
            context={'request': request}
        )

        serializer.is_valid(raise_exception=True)

        comment = serializer.save(user=request.user)

        response_data = TaskCommentSerializer(
            comment,
            context={'request': request}
        ).data

        response_data.pop('updated_at', None)

        return Response(
            response_data,
            status=status.HTTP_201_CREATED
        )

# 25. Master Data List and Create API
class MasterDataListCreateAPIView(APIView):

    renderer_classes = [JSONRenderer]
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    model = None
    serializer_class = None

    def get(self, request):

        records = self.model.objects.all().order_by('id')

        serializer = self.serializer_class(
            records,
            many=True
        )

        return Response(
            serializer.data,
            status=status.HTTP_200_OK
        )

    def post(self, request):

        serializer = self.serializer_class(
            data=request.data,
            context={'request': request}
        )

        serializer.is_valid(raise_exception=True)

        record = serializer.save(
            created_by=request.user,
            modified_by=None
        )

        return Response(
            self.serializer_class(
                record,
                context={'request': request}
            ).data,
            status=status.HTTP_201_CREATED
        )

# 26. Master Data Retrieve, Update, Partial Update and Delete API
class MasterDataDetailAPIView(APIView):

    renderer_classes = [JSONRenderer]
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    model = None
    serializer_class = None

    def get_object(self, pk):

        return get_object_or_404(
            self.model,
            pk=pk
        )

    def get(self, request, pk):

        record = self.get_object(pk)

        serializer = self.serializer_class(record)

        return Response(
            serializer.data,
            status=status.HTTP_200_OK
        )

    def put(self, request, pk):

        record = self.get_object(pk)

        serializer = self.serializer_class(
            record,
            data=request.data
        )

        serializer.is_valid(raise_exception=True)

        serializer.save(modified_by=request.user)

        return Response(
            serializer.data,
            status=status.HTTP_200_OK
        )

    def patch(self, request, pk):

        record = self.get_object(pk)

        serializer = self.serializer_class(
            record,
            data=request.data,
            partial=True
        )

        serializer.is_valid(raise_exception=True)

        serializer.save(modified_by=request.user)

        return Response(
            serializer.data,
            status=status.HTTP_200_OK
        )

    def delete(self, request, pk):

        record = self.get_object(pk)

        try:
            record.delete()

        except ProtectedError:
            return Response(
                {
                    'error': 'This record cannot be deleted because it is associated with existing records.'
                },
                status=status.HTTP_400_BAD_REQUEST
            )

        return Response(
            {
                'message': 'Record deleted successfully.'
            },
            status=status.HTTP_200_OK
        )

# 27. Project Type CRUD APIs
class ProjectTypeListCreateAPIView(MasterDataListCreateAPIView):
    model = ProjectType
    serializer_class = ProjectTypeCRUDSerializer

class ProjectTypeDetailAPIView(MasterDataDetailAPIView):
    model = ProjectType
    serializer_class = ProjectTypeCRUDSerializer

# 28. Project Status CRUD APIs
class ProjectStatusListCreateAPIView(MasterDataListCreateAPIView):
    model = ProjectStatus
    serializer_class = ProjectStatusCRUDSerializer

class ProjectStatusDetailAPIView(MasterDataDetailAPIView):
    model = ProjectStatus
    serializer_class = ProjectStatusCRUDSerializer

# 29. Task Status CRUD APIs
class TaskStatusListCreateAPIView(MasterDataListCreateAPIView):
    model = TaskStatus
    serializer_class = TaskStatusCRUDSerializer

class TaskStatusDetailAPIView(MasterDataDetailAPIView):
    model = TaskStatus
    serializer_class = TaskStatusCRUDSerializer 

# 30. Project Mapping List and Create API
class ProjectMappingListCreateAPIView(APIView):

    renderer_classes = [JSONRenderer]
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]
    serializer_class = ProjectMappingSerializer

    def get_modified_by_data(self, mapping):
        user = mapping.modified_by

        if not user:
            return None

        return {
            'id': user.id,
            'username': user.username,
            'first_name': user.first_name,
            'last_name': user.last_name,
            'email': user.email,
            'profiles': {
                'id': user.profile.id,
                'role': user.profile.name.lower(),
                'is_default': user.profile.is_default
            } if user.profile else None
        }

    def get_mapping_response_data(self, mapping, request):
        response_data = dict(
            ProjectMappingSerializer(
                mapping,
                context={'request': request}
            ).data
        )

        response_data.pop('id', None)
        response_data['mapping_id'] = mapping.id
        response_data['modified_by'] = self.get_modified_by_data(mapping)

        profile = getattr(request.user, 'profile', None)
        role = profile.name if profile else ''

        if role == 'Team Leader':
            response_data.pop('assign_to', None)

        return response_data

    def get(self, request, pk=None):

        user = request.user
        profile = getattr(user, 'profile', None)
        role = profile.name if profile else ''

        mappings = ProjectMapping.objects.select_related(
            'project',
            'created_by',
            'modified_by'
        ).prefetch_related(
            'assign_to',
            'developers'
        ).order_by('id')

        if role == 'Super Admin':
            pass

        elif role == 'Admin':
            mappings = mappings.exclude(
                Q(created_by__profile__name__iexact='Super Admin') |
                Q(project__created_by__profile__name__iexact='Super Admin')
            )

        elif role == 'Manager':
            mappings = mappings.filter(
                project__assigned_manager=user
            )

        elif role == 'Team Leader':
            mappings = mappings.filter(
                assign_to=user,
                developers__isnull=False
            )

        else:
            return Response(
                {
                    'error': 'You do not have permission to view project mappings.'
                },
                status=status.HTTP_403_FORBIDDEN
            )

        mappings = mappings.distinct()

        if role == 'Team Leader' and pk is None and not mappings.exists():
            return Response(
                {'error': 'You do not have permission.'},
                status=status.HTTP_404_NOT_FOUND
            )

        if pk is not None:

            mapping = mappings.filter(id=pk).first()

            if not mapping:
                return Response(
                    {'error': 'Project mapping not found.'},
                    status=status.HTTP_404_NOT_FOUND
                )

            serializer = ProjectMappingSerializer(
                mapping,
                context={'request': request}
            )

            mapping_data = dict(serializer.data)
            mapping_data.pop('id', None)
            mapping_data['mapping_id'] = mapping.id
            mapping_data['modified_by'] = self.get_modified_by_data(mapping)

            if role == 'Team Leader':
                mapping_data.pop('assign_to', None)

            elif role in ['Super Admin', 'Admin', 'Manager']:
                if not mapping.developers.exists():
                    mapping_data.pop('developers', None)

            return Response(
                mapping_data,
                status=status.HTTP_200_OK
            )

        if role == 'Manager' and not mappings.exists():
            return Response(
                {'message': 'No project mappings found'},
                status=status.HTTP_200_OK
            )

        response_data = []

        for mapping in mappings:

            serializer = ProjectMappingSerializer(
                mapping,
                context={'request': request}
            )

            mapping_data = dict(serializer.data)
            mapping_data.pop('id', None)
            mapping_data['mapping_id'] = mapping.id
            mapping_data['modified_by'] = self.get_modified_by_data(mapping)

            if role == 'Team Leader':
                mapping_data.pop('assign_to', None)

            elif role in ['Super Admin', 'Admin', 'Manager']:
                if not mapping.developers.exists():
                    mapping_data.pop('developers', None)

            response_data.append(mapping_data)

        return Response(
            {
                'count': len(response_data),
                'data': response_data
            },
            status=status.HTTP_200_OK
        )

    # Common method for Super Admin, Admin, Manager and Team Leader.
    def assign_developers(self, request, mapping):

        developers_data = request.data.get('developers')

        if not developers_data:
            return Response(
                {'error': 'Please provide at least one Developer ID.'},
                status=status.HTTP_400_BAD_REQUEST
            )

        serializer = ProjectMappingSerializer(
            mapping,
            data={
                'developers': developers_data
            },
            partial=True,
            context={
                'request': request,
                'mapping_action': 'assign_developers'
            }
        )

        serializer.is_valid(raise_exception=True)

        developers = serializer.validated_data.get('developers', [])

        if not developers:
            return Response(
                {'error': 'Please provide at least one Developer ID.'},
                status=status.HTTP_400_BAD_REQUEST
            )

        # Add Developers to the existing M2M field.
        mapping.developers.add(*developers)

        # Store assignment ownership against the user who assigned them.
        assignments = mapping.developer_assignments or {}

        assigned_by_id = str(request.user.id)

        existing_developers = assignments.get(
            assigned_by_id,
            []
        )

        existing_developers = [
            int(developer_id)
            for developer_id in existing_developers
        ]

        new_developer_ids = [
            developer.id
            for developer in developers
        ]

        assignments[assigned_by_id] = (
            existing_developers + new_developer_ids
        )

        mapping.developer_assignments = assignments
        mapping.modified_by = request.user
        mapping.save()

        return Response(
            {
                'message': 'Developer(s) assigned successfully.',
                'data': self.get_mapping_response_data(mapping, request)
            },
            status=status.HTTP_200_OK
        )

    def post(self, request, pk=None):

        user = request.user
        profile = getattr(user, 'profile', None)
        role = profile.name if profile else ''

        if role not in [
            'Super Admin',
            'Admin',
            'Manager'
        ]:
            return Response(
                {'error': 'You do not have permission.'},
                status=status.HTTP_403_FORBIDDEN
            )

        # Developers must be assigned through PATCH.
        if 'developers' in request.data:
            return Response(
                {
                    'error': 'Please use PATCH to assign Developers.'
                },
                status=status.HTTP_400_BAD_REQUEST
            )

        serializer = ProjectMappingSerializer(
            data=request.data,
            context={'request': request}
        )

        serializer.is_valid(raise_exception=True)

        project = serializer.validated_data['project']

        team_leaders = serializer.validated_data.get(
            'assign_to',
            []
        )

        if role == 'Admin' and (
            project.created_by
            and project.created_by.profile
            and project.created_by.profile.name == 'Super Admin'
        ):
            return Response(
                {'error': 'You do not have permission.'},
                status=status.HTTP_403_FORBIDDEN
            )

        existing_mapping = ProjectMapping.objects.filter(
            project=project
        ).order_by('id').first()

        if role == 'Admin' and existing_mapping and (
            existing_mapping.created_by
            and existing_mapping.created_by.profile
            and existing_mapping.created_by.profile.name == 'Super Admin'
        ):
            return Response(
                {'error': 'You do not have permission.'},
                status=status.HTTP_403_FORBIDDEN
            )

        if existing_mapping:
            return Response(
                {
                    'error': (
                        'Project mapping already exists for this project. '
                        'Please use PATCH to assign another Team Leader.'
                    )
                },
                status=status.HTTP_400_BAD_REQUEST
            )

        # Manager can create mapping only for their assigned project.
        if role == 'Manager' and project.assigned_manager_id != user.id:
            return Response(
                {
                    'error': 'You can assign Team Leaders only to your assigned projects.'
                },
                status=status.HTTP_400_BAD_REQUEST
            )

        mapping = ProjectMapping.objects.create(
            project=project,
            created_by=user,
            modified_by=user
        )

        if team_leaders:
            mapping.assign_to.add(*team_leaders)

        mapping.modified_by = user
        mapping.save()

        if role == 'Manager':

            for team_leader in team_leaders:

                if team_leader.email:

                    try:
                        send_mail(
                            subject=f'New Project Assignment: {project.project_title}',
                            message=(
                                f'Hello {team_leader.first_name or team_leader.username},\n\n'
                                f'You have been assigned to the project "{project.project_title}".\n'
                                f'Assigned by: {user.get_full_name() or user.username}\n\n'
                                'Please log in to view the project details.'
                            ),
                            from_email=None,
                            recipient_list=[team_leader.email],
                            fail_silently=False
                        )
                    except Exception as e:
                        print(f"Email sending failed: {str(e)}")

        return Response(
            {
                'message': 'Project mapping created successfully.',
                'data': self.get_mapping_response_data(mapping, request)
            },
            status=status.HTTP_201_CREATED
        )

    def patch(self, request, pk=None):

        user = request.user
        profile = getattr(user, 'profile', None)
        role = profile.name if profile else ''

        if role not in [
            'Super Admin',
            'Admin',
            'Manager',
            'Team Leader'
        ]:
            return Response(
                {'error': 'You do not have permission.'},
                status=status.HTTP_403_FORBIDDEN
            )

        project_id = None

        if pk is None:

            project_id = (
                request.data.get('project')
                or request.data.get('project_id')
            )

            if not project_id:
                return Response(
                    {'error': 'Please provide a project ID.'},
                    status=status.HTTP_400_BAD_REQUEST
                )

            try:
                project_id = int(project_id)
            except (TypeError, ValueError):
                return Response(
                    {'error': 'Project ID must be a valid integer.'},
                    status=status.HTTP_400_BAD_REQUEST
                )

        # Only project and assignment fields are accepted.
        allowed_fields = {
            'project',
            'project_id',
            'assign_to',
            'developers'
        }

        invalid_fields = set(request.data.keys()) - allowed_fields

        if invalid_fields:
            return Response(
                {
                    'error': f'Invalid field(s): {", ".join(sorted(invalid_fields))}.'
                },
                status=status.HTTP_400_BAD_REQUEST
            )

        if 'developers' in request.data and 'assign_to' in request.data:
            return Response(
                {
                    'error': 'Please assign Team Leaders and Developers separately.'
                },
                status=status.HTTP_400_BAD_REQUEST
            )

        mappings = ProjectMapping.objects.select_related(
            'project',
            'created_by',
            'modified_by'
        ).prefetch_related(
            'assign_to',
            'developers'
        )

        if role == 'Admin':
            mappings = mappings.exclude(
                Q(created_by__profile__name__iexact='Super Admin') |
                Q(project__created_by__profile__name__iexact='Super Admin')
            )

        elif role == 'Manager':
            mappings = mappings.filter(
                project__assigned_manager=user
            )

        elif role == 'Team Leader':
            mappings = mappings.filter(
                assign_to=user
            )

        if pk is not None:
            mapping = mappings.filter(id=pk).first()
        else:
            mapping = mappings.filter(project_id=project_id).first()

        if not mapping:
            return Response(
                {'error': 'Project mapping not found.'},
                status=status.HTTP_404_NOT_FOUND
            )

        # All four roles can assign Developers.
        if 'developers' in request.data:
            return self.assign_developers(request, mapping)

        # Team Leader cannot assign another Team Leader.
        if role == 'Team Leader' and 'developers' not in request.data:

            if 'assign_to' in request.data:
                return Response(
                    {
                        'error': 'Team Leaders can assign only Developers.'
                    },
                    status=status.HTTP_403_FORBIDDEN
                )

            return Response(
                {
                    'error': 'Please provide at least one Developer ID.'
                },
                status=status.HTTP_400_BAD_REQUEST
            )

        # Super Admin, Admin and Manager can assign Team Leaders.
        if 'assign_to' not in request.data:
            return Response(
                {'error': 'Please provide Team Leader ID(s) to assign.'},
                status=status.HTTP_400_BAD_REQUEST
            )

        update_data = request.data.copy()
        update_data.pop('project', None)
        update_data.pop('project_id', None)

        serializer = ProjectMappingSerializer(
            mapping,
            data=update_data,
            partial=True,
            context={
                'request': request,
                'mapping_action': 'assign_team_leaders'
            }
        )

        serializer.is_valid(raise_exception=True)

        team_leaders = serializer.validated_data.get('assign_to', [])

        if not team_leaders:
            return Response(
                {'error': 'Please provide at least one Team Leader ID.'},
                status=status.HTTP_400_BAD_REQUEST
            )

        mapping.assign_to.add(*team_leaders)

        mapping.modified_by = user
        mapping.save()

        if role == 'Manager':

            for team_leader in team_leaders:

                if team_leader.email:

                    try:
                        send_mail(
                            subject=f'New Project Assignment: {mapping.project.project_title}',
                            message=(
                                f'Hello {team_leader.first_name or team_leader.username},\n\n'
                                f'You have been assigned to the project "{mapping.project.project_title}".\n'
                                f'Assigned by: {user.get_full_name() or user.username}\n\n'
                                'Please log in to view the project details.'
                            ),
                            from_email=None,
                            recipient_list=[team_leader.email],
                            fail_silently=False
                        )
                    except Exception as e:
                        print(f"Email sending failed: {str(e)}")

        return Response(
            {
                'message': 'Team Leader assigned successfully.',
                'data': self.get_mapping_response_data(mapping, request)
            },
            status=status.HTTP_200_OK
        )

    def put(self, request, pk=None):

        user = request.user
        profile = getattr(user, 'profile', None)
        role = profile.name if profile else ''

        if role not in [
            'Super Admin',
            'Admin',
            'Manager',
            'Team Leader'
        ]:
            return Response(
                {'error': 'You do not have permission.'},
                status=status.HTTP_403_FORBIDDEN
            )

        project_id = None

        if pk is None:

            project_id = request.data.get('project')

            if not project_id:
                return Response(
                    {'error': 'Please provide a project ID.'},
                    status=status.HTTP_400_BAD_REQUEST
                )

            try:
                project_id = int(project_id)
            except (TypeError, ValueError):
                return Response(
                    {'error': 'Project ID must be a valid integer.'},
                    status=status.HTTP_400_BAD_REQUEST
                )

        # PUT accepts remove for Team Leaders, not assign_to.
        allowed_fields = {
            'project',
            'remove',
            'developers'
        }

        invalid_fields = set(request.data.keys()) - allowed_fields

        if invalid_fields:
            return Response(
                {
                    'error': f'Invalid field(s): {", ".join(sorted(invalid_fields))}.'
                },
                status=status.HTTP_400_BAD_REQUEST
            )

        # Do not allow multiple removal operations in one request.
        removal_fields = [
            field
            for field in ['remove', 'developers']
            if field in request.data
        ]

        if len(removal_fields) > 1:
            return Response(
                {
                    'error': 'Please remove Team Leaders and Developers separately.'
                },
                status=status.HTTP_400_BAD_REQUEST
            )

        mappings = ProjectMapping.objects.select_related(
            'project',
            'created_by',
            'modified_by'
        ).prefetch_related(
            'assign_to',
            'developers'
        )

        if role == 'Admin':
            mappings = mappings.exclude(
                Q(created_by__profile__name__iexact='Super Admin') |
                Q(project__created_by__profile__name__iexact='Super Admin')
            )

        elif role == 'Manager':
            mappings = mappings.filter(
                project__assigned_manager=user
            )

        elif role == 'Team Leader':
            mappings = mappings.filter(
                assign_to=user
            )

        if pk is not None:
            mapping = mappings.filter(id=pk).first()
        else:
            mapping = mappings.filter(project_id=project_id).first()

        if not mapping:
            return Response(
                {'error': 'Project mapping not found.'},
                status=status.HTTP_404_NOT_FOUND
            )

        if 'developers' in request.data:

            mapping_action = 'remove_developers'

        elif 'remove' in request.data:

            mapping_action = 'remove_team_leaders'

        else:
            return Response(
                {
                    'error': 'Please provide Developer ID(s) or Team Leader ID(s) to remove.'
                },
                status=status.HTTP_400_BAD_REQUEST
            )

        if role == 'Team Leader' and mapping_action != 'remove_developers':
            return Response(
                {
                    'error': 'Team Leaders can remove only Developers from their mapped projects.'
                },
                status=status.HTTP_403_FORBIDDEN
            )

        update_data = request.data.copy()
        update_data.pop('project', None)

        if 'remove' in update_data:
            update_data['assign_to'] = update_data.pop('remove')

        serializer = ProjectMappingSerializer(
            mapping,
            data=update_data,
            partial=True,
            context={
                'request': request,
                'mapping_action': mapping_action
            }
        )

        serializer.is_valid(raise_exception=True)

        if mapping_action == 'remove_developers':

            developers = serializer.validated_data.get('developers', [])

            assignments = mapping.developer_assignments or {}

            if role == 'Team Leader':

                team_leader_id = str(user.id)

                own_developer_ids = set(
                    int(developer_id)
                    for developer_id in assignments.get(
                        team_leader_id,
                        []
                    )
                )

                requested_ids = {
                    developer.id
                    for developer in developers
                }

                unauthorized_ids = requested_ids - own_developer_ids

                if unauthorized_ids:
                    return Response(
                        {
                            'error': (
                                f'Developer(s) with ID {sorted(unauthorized_ids)} '
                                'are not assigned to you.'
                            )
                        },
                        status=status.HTTP_403_FORBIDDEN
                    )

                assignments[team_leader_id] = [
                    developer_id
                    for developer_id in assignments.get(
                        team_leader_id,
                        []
                    )
                    if int(developer_id) not in requested_ids
                ]

                if not assignments[team_leader_id]:
                    assignments.pop(team_leader_id, None)

            else:

                for leader_id in list(assignments.keys()):

                    assignments[leader_id] = [
                        developer_id
                        for developer_id in assignments[leader_id]
                        if int(developer_id) not in {
                            developer.id for developer in developers
                        }
                    ]

                    if not assignments[leader_id]:
                        assignments.pop(leader_id, None)

            mapping.developers.remove(*developers)

            mapping.developer_assignments = assignments
            mapping.modified_by = user
            mapping.save()

            return Response(
                {
                    'message': 'Developer(s) removed successfully.',
                    'data': self.get_mapping_response_data(mapping, request)
                },
                status=status.HTTP_200_OK
            )

        team_leaders = serializer.validated_data.get('assign_to', [])

        if not team_leaders:
            return Response(
                {'error': 'Please provide Team Leader ID(s) to remove.'},
                status=status.HTTP_400_BAD_REQUEST
            )

        assignments = mapping.developer_assignments or {}

        for leader in team_leaders:

            tasks = ProjectTask.objects.filter(
                project=mapping.project,
                team_leader=leader
            ).distinct()

            for task in tasks:
                task.team_leader.remove(leader)

            mapping.assign_to.remove(leader)

            leader_developer_ids = assignments.pop(
                str(leader.id),
                []
            )

            if leader_developer_ids:
                mapping.developers.remove(
                    *[
                        int(developer_id)
                        for developer_id in leader_developer_ids
                    ]
                )

        mapping.developer_assignments = assignments
        mapping.modified_by = user
        mapping.save()

        return Response(
            {
                'message': 'Team Leader removed successfully.',
                'data': self.get_mapping_response_data(mapping, request)
            },
            status=status.HTTP_200_OK
        )

    def delete(self, request, pk=None):

        return Response(
            {
                'error': 'Project mappings cannot be deleted.'
            },
            status=status.HTTP_405_METHOD_NOT_ALLOWED
        )

#31. ProjectPercentageAPIView
class ProjectPercentageAPIView(APIView):

    permission_classes = [IsAuthenticated]

    def get(self, request, project_id=None):

        user = request.user
        role = user.profile.name if user.profile else ''

        # Dynamic permission check
        if role in ['Manager', 'Team Leader', 'Developer']:

            profile = getattr(user, 'profile', None)

            if not profile or not profile.permissions.filter(
                codename='view_project_percentage',
                content_type__app_label='users'
            ).exists():
                return Response(
                    {
                        'message': 'You do not have permission to view project percentages.'
                    },
                    status=status.HTTP_403_FORBIDDEN
                )

        total_subtasks_query = ProjectSubTask.objects.filter(
            task__project_id=OuterRef('pk'),
            is_deleted=False
        ).values(
            'task__project_id'
        ).annotate(
            total=Count('id')
        ).values('total')[:1]

        completed_subtasks_query = ProjectSubTask.objects.filter(
            task__project_id=OuterRef('pk'),
            is_deleted=False
        ).filter(
            Q(task_status__iexact='Completed') |
            Q(task_status__iexact='Complete')
        ).values(
            'task__project_id'
        ).annotate(
            total=Count('id')
        ).values('total')[:1]

        projects = Project.objects.filter(
            is_deleted=False
        ).annotate(
            total_subtasks=Coalesce(
                Subquery(total_subtasks_query, output_field=IntegerField()),
                Value(0)
            ),
            completed_subtasks=Coalesce(
                Subquery(completed_subtasks_query, output_field=IntegerField()),
                Value(0)
            )
        )

        # Super Admin
        if role == 'Super Admin':
            pass

        # Admin
        elif role == 'Admin':
            projects = projects.exclude(
                created_by__profile__name__iexact='Super Admin'
            )

        # Manager
        elif role == 'Manager':
            projects = projects.filter(
                assigned_manager=user
            )

        # Team Leader
        elif role == 'Team Leader':
            project_ids = ProjectMapping.objects.filter(
                assign_to=user
            ).values_list(
                'project_id',
                flat=True
            )

            projects = projects.filter(
                id__in=project_ids
            )

        # Developer
        elif role == 'Developer':
            project_ids = ProjectMapping.objects.filter(
                developers=user
            ).values_list(
                'project_id',
                flat=True
            )

            projects = projects.filter(
                id__in=project_ids
            )

        else:
            return Response(
                {
                    'message': 'You do not have permission to view project percentages.'
                },
                status=status.HTTP_403_FORBIDDEN
            )

        # Specific Project ID
        if project_id is not None:
            projects = projects.filter(id=project_id)

            if not projects.exists():
                return Response(
                    {'message': 'Project not found.'},
                    status=status.HTTP_404_NOT_FOUND
                )

        serializer = ProjectPercentageSerializer(
            projects,
            many=True
        )

        return Response({
            'message': 'Project percentage fetched successfully.',
            'count': projects.count(),
            'results': serializer.data
        }, status=status.HTTP_200_OK)

#32 CommonMassAPIView
class CommonMassAPIView(APIView):

    renderer_classes = [JSONRenderer]
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    MODEL_CONFIG = {
        'User': {
            'model': User,
            'serializer': UserUpdateSerializer,
        },
        'Client': {
            'model': Client,
            'serializer': ClientSerializer,
        },
        'Project': {
            'model': Project,
            'serializer': ProjectSerializer,
        },
        'ProjectTask': {
            'model': ProjectTask,
            'serializer': ProjectTaskSerializer,
        },
        'ProjectSubTask': {
            'model': ProjectSubTask,
            'serializer': ProjectSubTaskSerializer,
        },
        'Profile': {
            'model': Profile,
            'serializer': ProfileCRUDSerializer,
        },
    }

    def http_method_not_allowed(self, request, *args, **kwargs):

        method = request.method.upper()

        return Response(
            {
                'error': f'{method} method is not allowed.'
            },
            status=status.HTTP_405_METHOD_NOT_ALLOWED
        )

    def get_role(self, request):

        profile = getattr(request.user, 'profile', None)

        return profile.name if profile else ''

    # DYNAMIC PERMISSION CHECK
    def has_bulk_permission(self, request, codename):

        profile = getattr(request.user, 'profile', None)

        if not profile:
            return False

        return profile.permissions.filter(
            codename=codename,
            content_type__app_label='users'
        ).exists()

    def get_accessible_queryset(self, request, model_name, action):

        user = request.user
        role = self.get_role(request)

        model = self.MODEL_CONFIG[model_name]['model']

        queryset = model.objects.all()

        # USER
        if model == User:

            if role == 'Super Admin':
                return queryset

            elif role == 'Admin':

                return queryset.filter(
                    created_by=user
                ).exclude(
                    profile__name__iexact='Super Admin'
                )

            return None

        # CLIENT
        if model == Client:

            if role == 'Super Admin':
                return queryset

            elif role == 'Admin':
                return queryset.filter(created_by=user)

            return None

        # PROJECT
        if model == Project:

            if role == 'Super Admin':
                return queryset

            elif role == 'Admin':

                if action == 'delete':
                    return queryset.filter(created_by=user)

                return queryset

            elif role == 'Manager':

                if action == 'delete':
                    return None

                return queryset.filter(
                    assigned_manager=user
                )

            return None

        # PROJECT TASK
        if model == ProjectTask:

            queryset = queryset.filter(is_deleted=False)

            if role == 'Super Admin':
                return queryset

            elif role == 'Admin':

                if action == 'delete':
                    return queryset.exclude(
                        created_by__profile__name__iexact='Super Admin'
                    )

                return queryset

            elif role == 'Manager':

                if action == 'delete':
                    return queryset.filter(
                        project__assigned_manager=user
                    )

                return queryset.filter(
                    project__assigned_manager=user
                )

            elif role == 'Team Leader':

                return queryset.filter(created_by=user)

            elif role == 'Developer':

                if action == 'delete':
                    return None

                return queryset.filter(developers=user)

            return None

        # PROJECT SUBTASK
        if model == ProjectSubTask:

            queryset = queryset.filter(
                is_deleted=False,
                task__is_deleted=False
            )

            # UPDATE PERMISSIONS
            if action == 'update':

                if role == 'Super Admin':
                    return queryset

                elif role == 'Admin':

                    return queryset.exclude(
                        created_by__profile__name__iexact='Super Admin'
                    )

                elif role == 'Manager':

                    return (
                        queryset.filter(created_by=user) |
                        queryset.filter(
                            task__project__assigned_manager=user
                        )
                    ).distinct()

                elif role == 'Team Leader':

                    return queryset.filter(created_by=user)

                elif role == 'Developer':

                    return queryset.filter(developer=user)

                return None

            # DELETE PERMISSIONS
            if action == 'delete':

                if role == 'Super Admin':
                    return queryset

                elif role == 'Admin':

                    return queryset.exclude(
                        task__project__created_by__profile__name__iexact='Super Admin'
                    )

                elif role == 'Manager':

                    return queryset.filter(
                        task__project__assigned_manager=user
                    ).filter(
                        Q(created_by=user) |
                        Q(created_by__profile__name__iexact='Team Leader')
                    )

                elif role == 'Team Leader':

                    return queryset.filter(created_by=user)

                return None

            return None

        # PROFILE
        if model == Profile:

            if role == 'Super Admin':

                return queryset.filter(
                    Q(created_by__profile__name__iexact='Super Admin') |
                    Q(created_by__profile__name__iexact='Admin')
                )

            elif role == 'Admin':

                return queryset.filter(created_by=user)

            return None

        return None

    def validate_ids(self, request):

        ids = request.data.get('ids')

        if (
            not isinstance(ids, list)
            or not ids
            or any(
                not isinstance(pk, int) or pk <= 0
                for pk in ids
            )
        ):
            return None

        if len(ids) != len(set(ids)):
            return None

        return ids

    def update_records(self, request, model_name):

        if model_name in ['ProjectMapping', 'TaskComment']:

            return Response(
                {'error': 'Bulk update is not allowed for this model.'},
                status=status.HTTP_405_METHOD_NOT_ALLOWED
            )

        if model_name not in self.MODEL_CONFIG:

            return Response(
                {'error': 'Invalid model name.'},
                status=status.HTTP_400_BAD_REQUEST
            )

        # DYNAMIC BULK UPDATE PERMISSION
        role = self.get_role(request)

        if role in ['Manager', 'Team Leader', 'Developer']:

            if not self.has_bulk_permission(request, 'bulk_update'):

                return Response(
                    {'error': 'You do not have permission to perform bulk update.'},
                    status=status.HTTP_403_FORBIDDEN
                )

        ids = self.validate_ids(request)

        if ids is None:

            return Response(
                {'error': 'Please provide a valid list of record IDs.'},
                status=status.HTTP_400_BAD_REQUEST
            )

        update_data = request.data.get('data')

        if not isinstance(update_data, dict) or not update_data:

            return Response(
                {'error': 'Please provide valid update data.'},
                status=status.HTTP_400_BAD_REQUEST
            )

        if 'action' in update_data:

            return Response(
                {'error': 'Action is not allowed in bulk update.'},
                status=status.HTTP_400_BAD_REQUEST
            )

        if model_name == 'User' and len(update_data) != 1:

            return Response(
                {'error': 'Only one field can be updated at a time.'},
                status=status.HTTP_400_BAD_REQUEST
            )

        queryset = self.get_accessible_queryset(
            request,
            model_name,
            'update'
        )

        if queryset is None:

            return Response(
                {'error': 'You do not have permission.'},
                status=status.HTTP_403_FORBIDDEN
            )

        records = list(
            queryset.filter(id__in=ids).order_by('id')
        )

        if len(records) != len(ids):

            return Response(
                {'error': 'You do not have permission.'},
                status=status.HTTP_403_FORBIDDEN
            )

        role = self.get_role(request)

        # USER ALREADY UPDATED CHECK
        if model_name == 'User':

            serializer_class = self.MODEL_CONFIG[model_name]['serializer']

            unchanged_count = 0

            try:

                for record in records:

                    serializer = serializer_class(
                        record,
                        data=update_data,
                        partial=True,
                        context={'request': request}
                    )

                    serializer.is_valid(raise_exception=True)

                    is_unchanged = True

                    for field, new_value in serializer.validated_data.items():

                        current_value = getattr(record, field, None)

                        if hasattr(current_value, 'pk'):
                            current_value = current_value.pk

                        if hasattr(new_value, 'pk'):
                            new_value = new_value.pk

                        if current_value != new_value:
                            is_unchanged = False
                            break

                    if is_unchanged:
                        unchanged_count += 1

            except ValidationError as exc:

                return Response(
                    {'error': exc.detail},
                    status=status.HTTP_400_BAD_REQUEST
                )

            if unchanged_count == len(records):

                return Response(
                    {
                        'error': (
                            'User is already updated with the provided details.'
                        )
                    },
                    status=status.HTTP_400_BAD_REQUEST
                )

        # PROJECT FIELD PERMISSIONS
        if model_name == 'Project':

            if role == 'Manager':

                allowed_fields = {'description', 'status'}

                if not set(update_data.keys()).issubset(allowed_fields):

                    return Response(
                        {'error': 'You do not have permission.'},
                        status=status.HTTP_403_FORBIDDEN
                    )

            elif role == 'Admin':

                allowed_fields = {'status', 'description'}

                for record in records:

                    if record.created_by_id == request.user.id:
                        continue

                    if not set(update_data.keys()).issubset(allowed_fields):

                        return Response(
                            {'error': 'You do not have permission.'},
                            status=status.HTTP_403_FORBIDDEN
                        )

        # PROJECT TASK FIELD PERMISSIONS
        if model_name == 'ProjectTask':

            incoming_fields = set(update_data.keys())

            if role == 'Admin':

                allowed_fields = {'description', 'task_status'}

                for record in records:

                    creator_role = (
                        record.created_by.profile.name
                        if record.created_by and record.created_by.profile
                        else ''
                    )

                    if creator_role == 'Super Admin':

                        if not incoming_fields.issubset(allowed_fields):

                            return Response(
                                {'error': 'You do not have permission.'},
                                status=status.HTTP_403_FORBIDDEN
                            )

            elif role == 'Manager':

                allowed_fields = {'description', 'task_status'}

                for record in records:

                    creator_role = (
                        record.created_by.profile.name
                        if record.created_by and record.created_by.profile
                        else ''
                    )

                    if creator_role not in ['Manager', 'Team Leader']:

                        if not incoming_fields.issubset(allowed_fields):

                            return Response(
                                {'error': 'You do not have permission.'},
                                status=status.HTTP_403_FORBIDDEN
                            )

            elif role == 'Developer':

                allowed_fields = {'task_status'}

                if not incoming_fields.issubset(allowed_fields):

                    return Response(
                        {'error': 'You do not have permission.'},
                        status=status.HTTP_403_FORBIDDEN
                    )

        # PROJECT SUBTASK FIELD PERMISSIONS
        if model_name == 'ProjectSubTask':

            incoming_fields = set(update_data.keys())

            allowed_fields = {
                'description',
                'task_status',
            }

            if role == 'Super Admin':
                pass

            elif role == 'Admin':

                for record in records:

                    creator_role = (
                        record.created_by.profile.name
                        if record.created_by and record.created_by.profile
                        else ''
                    )

                    if creator_role == 'Super Admin':

                        return Response(
                            {'error': 'You do not have permission.'},
                            status=status.HTTP_403_FORBIDDEN
                        )

            elif role == 'Manager':

                for record in records:

                    creator_role = (
                        record.created_by.profile.name
                        if record.created_by and record.created_by.profile
                        else ''
                    )

                    if creator_role in ['Manager', 'Team Leader']:
                        continue

                    if not incoming_fields.issubset(allowed_fields):

                        return Response(
                            {'error': 'You do not have permission.'},
                            status=status.HTTP_403_FORBIDDEN
                        )

            elif role == 'Team Leader':

                for record in records:

                    if record.created_by_id != request.user.id:

                        return Response(
                            {'error': 'You do not have permission.'},
                            status=status.HTTP_403_FORBIDDEN
                        )

            elif role == 'Developer':

                if not incoming_fields.issubset({'task_status'}):

                    return Response(
                        {'error': 'You do not have permission.'},
                        status=status.HTTP_403_FORBIDDEN
                    )

            else:

                return Response(
                    {'error': 'You do not have permission.'},
                    status=status.HTTP_403_FORBIDDEN
                )

        if model_name == 'Project' and 'description' in update_data:

            for record in records:

                if record.description == update_data['description']:

                    return Response(
                        {'error': 'Project description is already added.'},
                        status=status.HTTP_400_BAD_REQUEST
                    )

        serializer_class = self.MODEL_CONFIG[model_name]['serializer']

        updated_records = []

        try:

            with transaction.atomic():

                for record in records:

                    serializer = serializer_class(
                        record,
                        data=update_data,
                        partial=True,
                        context={'request': request}
                    )

                    serializer.is_valid(raise_exception=True)

                    updated_record = serializer.save()

                    if hasattr(updated_record, 'modified_by'):

                        updated_record.modified_by = request.user

                        updated_record.save(
                            update_fields=['modified_by', 'updated_at']
                        )

                    updated_records.append(updated_record.id)

        except ValidationError as exc:

            return Response(
                {'error': exc.detail},
                status=status.HTTP_400_BAD_REQUEST
            )

        return Response(
            {
                'message': 'Records updated successfully.',
                'updated_count': len(updated_records),
                'updated_ids': updated_records
            },
            status=status.HTTP_200_OK
        )

    def delete_records(self, request, model_name):

        if model_name == 'ProjectMapping':

            return Response(
                {'error': 'Project mappings cannot be deleted.'},
                status=status.HTTP_405_METHOD_NOT_ALLOWED
            )

        if model_name == 'TaskComment':

            return Response(
                {'error': 'Bulk delete is not allowed for this model.'},
                status=status.HTTP_405_METHOD_NOT_ALLOWED
            )

        if model_name not in self.MODEL_CONFIG:

            return Response(
                {'error': 'Invalid model name.'},
                status=status.HTTP_400_BAD_REQUEST
            )

        ids = self.validate_ids(request)

        if ids is None:

            return Response(
                {'error': 'Please provide a valid list of record IDs.'},
                status=status.HTTP_400_BAD_REQUEST
            )

        # DYNAMIC BULK DELETE PERMISSION
        role = self.get_role(request)

        if role in ['Manager', 'Team Leader', 'Developer']:

            if not self.has_bulk_permission(request, 'bulk_delete'):

                return Response(
                    {'error': 'You do not have permission to perform bulk delete.'},
                    status=status.HTTP_403_FORBIDDEN
                )

        # PROFILE DELETE PERMISSION
        if model_name == 'Profile':

            role = self.get_role(request)

            if role not in ['Super Admin', 'Admin']:

                return Response(
                    {'error': 'You do not have permission.'},
                    status=status.HTTP_403_FORBIDDEN
                )

        # ACCESSIBLE QUERYSET
        queryset = self.get_accessible_queryset(
            request,
            model_name,
            'delete'
        )

        if queryset is None:

            return Response(
                {'error': 'You do not have permission.'},
                status=status.HTTP_403_FORBIDDEN
            )

        model = self.MODEL_CONFIG[model_name]['model']

        existing_queryset = model.objects.filter(id__in=ids)

        if model_name == 'User':

            existing_queryset = existing_queryset.filter(
                is_deleted=False
            ).exclude(
                Q(status='Inactive') &
                Q(profile__name__iexact='Client')
            )

        elif model_name == 'Client':

            existing_queryset = existing_queryset.filter(
                status='Active'
            )

        elif model_name in ['Project', 'ProjectTask', 'ProjectSubTask']:

            existing_queryset = existing_queryset.filter(
                is_deleted=False
            )

        existing_ids = set(
            existing_queryset.values_list('id', flat=True)
        )

        missing_ids = set(ids) - existing_ids

        if missing_ids:

            return Response(
                {
                    'error': f'{model_name} ID does not exist.'
                },
                status=status.HTTP_404_NOT_FOUND
            )

        records = list(
            queryset.filter(id__in=ids).order_by('id')
        )

        if len(records) != len(ids):

            return Response(
                {'error': 'You do not have permission.'},
                status=status.HTTP_403_FORBIDDEN
            )

        try:

            with transaction.atomic():

                for record in records:

                    # USER SOFT DELETE
                    if isinstance(record, User):

                        record.status = 'Inactive'

                        if (
                            record.profile
                            and record.profile.name.strip().lower() == 'client'
                        ):

                            record.save(update_fields=['status'])

                        else:

                            record.is_deleted = True
                            record.modified_by = request.user

                            record.save(
                                update_fields=[
                                    'status',
                                    'is_deleted',
                                    'modified_by',
                                    'updated_at'
                                ]
                            )

                    # CLIENT SOFT DELETE
                    elif isinstance(record, Client):

                        record.status = 'Inactive'

                        record.save(update_fields=['status'])

                    # PROJECT SOFT DELETE
                    elif isinstance(record, Project):

                        record.status = 'Inactive'
                        record.is_deleted = True
                        record.modified_by = request.user

                        record.save(
                            update_fields=[
                                'status',
                                'is_deleted',
                                'modified_by',
                                'updated_at'
                            ]
                        )

                    # PROJECT TASK SOFT DELETE
                    elif isinstance(record, ProjectTask):

                        record.is_deleted = True
                        record.modified_by = request.user

                        record.save(
                            update_fields=[
                                'is_deleted',
                                'modified_by',
                                'updated_at'
                            ]
                        )

                        subtasks = ProjectSubTask.objects.filter(
                            task=record,
                            is_deleted=False
                        )

                        for subtask in subtasks:

                            subtask.is_deleted = True
                            subtask.modified_by = request.user

                            subtask.save(
                                update_fields=[
                                    'is_deleted',
                                    'modified_by',
                                    'updated_at'
                                ]
                            )

                    # PROJECT SUBTASK SOFT DELETE
                    elif isinstance(record, ProjectSubTask):

                        record.is_deleted = True
                        record.modified_by = request.user

                        record.save(
                            update_fields=[
                                'is_deleted',
                                'modified_by',
                                'updated_at'
                            ]
                        )

                    # PROFILE HARD DELETE
                    elif isinstance(record, Profile):

                        record.delete()

        except ProtectedError:

            return Response(
                {
                    'error': (
                        'One or more records cannot be deleted because '
                        'they are associated with existing records.'
                    )
                },
                status=status.HTTP_400_BAD_REQUEST
            )

        except ValidationError as exc:

            return Response(
                {'error': exc.detail},
                status=status.HTTP_400_BAD_REQUEST
            )

        if len(records) == 1:

            message = f'{model_name} deleted successfully.'

        else:

            message = f'{model_name} records deleted successfully.'

        return Response(
            {
                'message': message,
                'deleted_count': len(records),
                'deleted_ids': ids
            },
            status=status.HTTP_200_OK
        )

    def post(self, request):

        model_name = request.data.get('model')

        # Both string and single-item list are allowed
        if isinstance(model_name, list):

            if len(model_name) != 1:
                return Response(
                    {
                        'error': 'Only one model is allowed at a time.'
                    },
                    status=status.HTTP_400_BAD_REQUEST
                )

            model_name = model_name[0]

        # Validate model name
        if not isinstance(model_name, str) or not model_name.strip():
            return Response(
                {
                    'error': 'Model must be a valid string or a single-item list.'
                },
                status=status.HTTP_400_BAD_REQUEST
            )

        model_name = model_name.strip()

        if model_name not in self.MODEL_CONFIG:
            return Response(
                {
                    'error': 'Invalid model name.'
                },
                status=status.HTTP_400_BAD_REQUEST
            )

        if 'data' in request.data:
            return self.update_records(request, model_name)

        return self.delete_records(request, model_name)
    
#33 Profile Permission Assign API
class ProfilePermissionAPIView(APIView):

    renderer_classes = [JSONRenderer]
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    model_names = {
        'projectattachment': 'ProjectAttachment',
        'projectmapping': 'ProjectMapping',
        'projectstatus': 'ProjectStatus',
        'projectsubtask': 'ProjectSubTask',
        'projecttask': 'ProjectTask',
        'projecttype': 'ProjectType',
        'taskcomment': 'TaskComment',
        'taskstatus': 'TaskStatus',
    }

    def handle_exception(self, exc):

        if isinstance(exc, MethodNotAllowed):
            method = self.request.method

            return Response(
                {
                    'message': f'Method {method} is not allowed.'
                },
                status=status.HTTP_405_METHOD_NOT_ALLOWED
            )

        return super().handle_exception(exc)

    def get(self, request):

        model = request.query_params.get('model')

        permissions = Permission.objects.select_related(
            'content_type'
        ).filter(
            content_type__app_label='users'
        ).exclude(
            content_type__model__in=[
                'useraddress',
                'usercommunication',
                'projectattachment',
                'projectstatus',
                'projecttype',
                'taskstatus'
            ]
        )

        # Single model permissions
        if model:

            model_key = model.strip().lower()

            if model_key in [
                'useraddress',
                'usercommunication',
                'projectattachment',
                'projectstatus',
                'projecttype',
                'taskstatus'
            ]:
                return Response(
                    {'message': 'Model not found.'},
                    status=status.HTTP_404_NOT_FOUND
                )

            permissions = permissions.filter(
                content_type__model=model_key
            )

            if not permissions.exists():
                return Response(
                    {'message': 'Model not found.'},
                    status=status.HTTP_404_NOT_FOUND
                )

        permissions = permissions.order_by(
            'content_type__model',
            'id'
        )

        response_data = {}

        for permission in permissions:

            model_key = permission.content_type.model

            model_name = self.model_names.get(
                model_key,
                model_key.capitalize()
            )

            if model_name not in response_data:
                response_data[model_name] = []

            response_data[model_name].append(
                {
                    'id': permission.id,
                    'code_name': permission.codename,
                    'label': permission.name
                }
            )

        # User ko sabse upar rakho
        if not model:
            response_data = {
                key: response_data[key]
                for key in ['User'] + [
                    key for key in response_data
                    if key != 'User'
                ]
            }

        return Response(
            response_data,
            status=status.HTTP_200_OK
        )

#34 MetadataAPIView
class MetadataAPIView(APIView):

    renderer_classes = [JSONRenderer]
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def get(self, request):

        # USER / PROFILE
        profiles = Profile.objects.all().order_by('-id')
        user_items = [
            {
                'id': item.id,
                'name': item.name,
                'is_default': item.is_default
            }
            for item in profiles
        ]

        # PROJECT TYPE
        project_types = ProjectType.objects.all().order_by('id')
        project_type_items = [
            {
                'id': item.id,
                'name': item.name,
                'is_default': item.is_default
            }
            for item in project_types
        ]

        # PROJECT STATUS
        project_statuses = ProjectStatus.objects.all().order_by('id')
        project_items = [
            {
                'id': item.id,
                'name': item.name,
                'is_default': item.is_default
            }
            for item in project_statuses
        ]

        # TASK STATUS
        task_statuses = TaskStatus.objects.all().order_by('id')
        task_items = [
            {
                'id': item.id,
                'name': item.name,
                'is_default': item.is_default
            }
            for item in task_statuses
        ]

        # SUBTASK STATUS
        subtask_items = [
            {
                'id': item.id,
                'name': item.name,
                'is_default': item.is_default
            }
            for item in task_statuses
        ]

        response_data = {
            'user': {
                'name': 'Profile',
                'endpoint': 'user',
                'total_count': len(user_items),
                'items': user_items
            },
            'project_type': {
                'name': 'Project Type',
                'endpoint': 'project-type',
                'total_count': len(project_type_items),
                'items': project_type_items
            },
            'project': {
                'name': 'Project Status',
                'endpoint': 'project-status',
                'total_count': len(project_items),
                'items': project_items
            },
            'task': {
                'name': 'Task Status',
                'endpoint': 'task-status',
                'total_count': len(task_items),
                'items': task_items
            },
            'subtask': {
                'name': 'SubTask Status',
                'endpoint': 'subtask-status',
                'total_count': len(subtask_items),
                'items': subtask_items
            }
        }

        return Response(response_data, status=status.HTTP_200_OK)

    def http_method_not_allowed(self, request, *args, **kwargs):
        return Response(
            {'message': f'{request.method} method is not allowed.'},
            status=status.HTTP_405_METHOD_NOT_ALLOWED
        )



# Issue List and Create API
class IssueListCreateAPIView(APIView):

    renderer_classes = [JSONRenderer]
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def get(self, request):

        if not request.user.has_perm('users.view_issue'):
            return Response(
                {'error': 'You do not have permission to view issues.'},
                status=status.HTTP_403_FORBIDDEN
            )

        if request.user.has_perm('users.add_issue'):
            issues = Issue.objects.all()
        else:
            issues = Issue.objects.filter(
                developer=request.user
            )

        serializer = IssueSerializer(
            issues.order_by('-id'),
            many=True,
            context={'request': request}
        )

        return Response(
            {
                'message': 'Issues fetched successfully.',
                'data': serializer.data
            },
            status=status.HTTP_200_OK
        )

    def post(self, request):

        serializer = IssueSerializer(
            data=request.data,
            context={'request': request}
        )

        if serializer.is_valid():
            issue = serializer.save(
                created_by=request.user,
                modified_by=request.user
            )

            return Response(
                {
                    'message': 'Issue created successfully.',
                    'data': IssueSerializer(
                        issue,
                        context={'request': request}
                    ).data
                },
                status=status.HTTP_201_CREATED
            )

        return Response(
            {'error': serializer.errors},
            status=status.HTTP_400_BAD_REQUEST
        )



# Issue Detail API
class IssueDetailAPIView(APIView):

    renderer_classes = [JSONRenderer]
    authentication_classes = [JWTAuthentication]
    permission_classes = [IsAuthenticated]

    def get_issue(self, request, pk):

        # Users with add permission can access all issues.
        if request.user.has_perm('users.add_issue'):
            queryset = Issue.objects.all()
        else:
            queryset = Issue.objects.filter(developer=request.user)

        return get_object_or_404(queryset, id=pk)

    def get(self, request, pk):

        if not request.user.has_perm('users.view_issue'):
            return Response(
                {'error': 'You do not have permission to view issues.'},
                status=status.HTTP_403_FORBIDDEN
            )

        issue = self.get_issue(request, pk)

        serializer = IssueSerializer(
            issue,
            context={'request': request}
        )

        return Response(
            {
                'message': 'Issue fetched successfully.',
                'data': serializer.data
            },
            status=status.HTTP_200_OK
        )

    def put(self, request, pk):
        return self.update_issue(request, pk, partial=False)

    def patch(self, request, pk):
        return self.update_issue(request, pk, partial=True)

    def update_issue(self, request, pk, partial=False):

        if not request.user.has_perm('users.change_issue'):
            return Response(
                {'error': 'You do not have permission to update issues.'},
                status=status.HTTP_403_FORBIDDEN
            )

        issue = self.get_issue(request, pk)

        serializer = IssueSerializer(
            issue,
            data=request.data,
            partial=partial,
            context={'request': request}
        )

        if serializer.is_valid():
            issue = serializer.save(modified_by=request.user)

            return Response(
                {
                    'message': 'Issue updated successfully.',
                    'data': IssueSerializer(
                        issue,
                        context={'request': request}
                    ).data
                },
                status=status.HTTP_200_OK
            )

        return Response(
            {'error': serializer.errors},
            status=status.HTTP_400_BAD_REQUEST
        )

    def delete(self, request, pk):

        if not request.user.has_perm('users.delete_issue'):
            return Response(
                {'error': 'You do not have permission to delete issues.'},
                status=status.HTTP_403_FORBIDDEN
            )

        issue = self.get_issue(request, pk)
        issue.delete()

        return Response(
            {'message': 'Issue deleted successfully.'},
            status=status.HTTP_200_OK
        )
    

