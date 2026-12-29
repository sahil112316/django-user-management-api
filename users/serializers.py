from datetime import timedelta
from django.core.mail import send_mail
from django.utils import timezone
from django.db.models import Q
from .models import Issue
from django.conf import settings
import logging
logger = logging.getLogger(__name__)
from django.utils.dateparse import parse_date
import json
from django.db import transaction
from django.contrib.auth.models import Permission

from rest_framework import serializers
from rest_framework_simplejwt.tokens import RefreshToken

from .models import (
    User, Client, Project, Profile, ProjectAttachment,
    ProjectTask, TaskComment, ProjectType, ProjectStatus, TaskStatus,
    ProjectMapping,ProjectSubTask,UserAddress,
    UserCommunication,
)

#1. Project Manager Assignment Field
class FlexibleManagerField(serializers.RelatedField):
    queryset = User.objects.all()

    def to_representation(self, value):
        if value:
            return ManagerSerializer(value).data
        return None

    def to_internal_value(self, data):

        if isinstance(data, bool):
            raise serializers.ValidationError(
                'Invalid input for assigned_manager.'
            )

        # Integer ID or numeric string ID
        if isinstance(data, int) or (
            isinstance(data, str) and data.strip().isdigit()
        ):
            try:
                user = User.objects.select_related('profile').get(
                    pk=int(data)
                )
            except User.DoesNotExist:
                raise serializers.ValidationError(
                    'User with this ID does not exist.'
                )

        elif isinstance(data, str):
            data = data.strip()

            matched_users = list(
                User.objects.select_related('profile').filter(
                    Q(username__iexact=data) |
                    Q(email__iexact=data)
                )[:2]
            )

            if not matched_users:
                raise serializers.ValidationError(
                    'User with this username or email does not exist.'
                )

            if len(matched_users) > 1:
                raise serializers.ValidationError(
                    'Multiple users found. Please provide a unique username or email.'
                )

            user = matched_users[0]

        else:
            raise serializers.ValidationError(
                'Invalid input for assigned_manager.'
            )

        if user.status != 'Active':
            raise serializers.ValidationError(
                'Inactive users cannot be assigned as project manager.'
            )

        profile = getattr(user, 'profile', None)

        if not profile or profile.name.strip().lower() != 'manager':
            raise serializers.ValidationError(
                'Only users with Manager role can be assigned as project manager.'
            )

        return user

# 2. User Login Serializer
class LoginSerializer(serializers.Serializer):
    email = serializers.EmailField(
        required=True,
        error_messages={
            'required': 'Email is required.',
            'invalid': 'Enter a valid email address.',
            'blank': 'Email cannot be blank.',
            'null': 'Email cannot be null.',
        }
    )

    password = serializers.CharField(
        write_only=True,
        required=True,
        error_messages={
            'required': 'Password is required.',
            'blank': 'Password cannot be blank.',
            'null': 'Password cannot be null.',
        }
    )

    def validate(self, data):
        email = data['email']
        password = data['password']

        try:
            user = User.objects.get(email=email)
        except User.DoesNotExist:
            raise serializers.ValidationError({
                'email': ['Invalid email.']
            })

        if user.status != 'Active':
            raise serializers.ValidationError(
                'User account is inactive.'
            )

        if not user.check_password(password):
            raise serializers.ValidationError({
                'password': ['Incorrect password.']
            })

        refresh = RefreshToken.for_user(user)

        profile = user.profile

        # Fetch permissions assigned directly to this user.
        permission_ids = set(
    user.user_permissions.filter(
        content_type__app_label='users'
    ).values_list('id', flat=True)
)

        if user.profile_id:
            permission_ids.update(
                user.profile.permissions.filter(
                    content_type__app_label='users'
                ).values_list('id', flat=True)
            )

        assigned_permissions = Permission.objects.filter(
            id__in=permission_ids,
            content_type__app_label='users'
        ).select_related(
            'content_type'
        ).order_by('id')

        permissions = []

        for permission in assigned_permissions:
            codename = permission.codename

            if codename.startswith('view_'):
                permission_type = 'view'
            elif codename.startswith('add_'):
                permission_type = 'add'
            elif codename.startswith('change_'):
                permission_type = 'change'
            elif codename.startswith('delete_'):
                permission_type = 'delete'
            else:
                permission_type = 'custom'

            permissions.append({
                'id': permission.id,
                'code_name': permission.codename,
                'label': permission.name
            })

        return {
            'message': 'Login successful.',
            'user_id': user.id,
            'email': user.email,
            'role': profile.name if profile else None,
            'profile': {
                'id': profile.id,
                'name': profile.name
            } if profile else None,
            'permissions': permissions,
            'refresh': str(refresh),
            'access': str(refresh.access_token),
        }

# 3. Send OTP Serializer
class SendOTPSerializer(serializers.Serializer):
    email = serializers.EmailField(
        required=True,
        error_messages={
            'required': 'Email is required.',
            'invalid': 'Enter a valid email address.',
            'blank': 'Email cannot be blank.',
            'null': 'Email cannot be null.',
        }
    )

    def validate(self, data):
        email = data['email']

        try:
            user = User.objects.get(email=email)
        except User.DoesNotExist:
            raise serializers.ValidationError(
                'User with this email does not exist.'
            )

        if user.status != 'Active':
            raise serializers.ValidationError({
                'active_user_not_found': 'Active user not found.'
            })

        now = timezone.now()
        twelve_hours_ago = now - timedelta(hours=12)

        if user.otp_request_timestamps is None:
            user.otp_request_timestamps = []

        valid_timestamps = []
        for t_str in user.otp_request_timestamps:
            try:
                t_dt = timezone.datetime.fromisoformat(t_str)
                if timezone.is_naive(t_dt):
                    t_dt = timezone.make_aware(t_dt)
                if t_dt > twelve_hours_ago:
                    valid_timestamps.append(t_str)
            except (ValueError, TypeError):
                pass

        if len(valid_timestamps) >= 3:
            raise serializers.ValidationError(
                'You have exceeded the maximum number of OTP requests. '
                'Please try again after 12 hours.'
            )

        valid_timestamps.append(now.isoformat())
        user.otp_request_timestamps = valid_timestamps
        user.save(update_fields=['otp_request_timestamps'])

        data['user'] = user
        return data

# 4. Verify OTP Serializer
class VerifyOTPSerializer(serializers.Serializer):
    email = serializers.EmailField(
        required=True,
        error_messages={
            'required': 'Email is required.',
            'invalid': 'Enter a valid email address.',
            'blank': 'Email cannot be blank.',
            'null': 'Email cannot be null.',
        }
    )

    otp = serializers.CharField(
        max_length=6,
        required=True,
        error_messages={
            'required': 'OTP is required.',
            'blank': 'OTP cannot be blank.',
            'null': 'OTP cannot be null.',
            'max_length': 'OTP must not exceed 6 characters.',
        }
    )

    def validate(self, attrs):
        email = attrs['email']
        otp = attrs['otp']

        try:
            user = User.objects.get(
                email=email,
                status='Active'
            )
        except User.DoesNotExist:
            raise serializers.ValidationError({
                'active_user_not_found': 'Active user not found.'
            })

        if (
            user.otp != otp
            or getattr(user, 'is_otp_used', False) is True
            or user.otp_expires_at is None
            or user.otp_expires_at <= timezone.now()
        ):
            raise serializers.ValidationError({
                'invalid_otp': 'Invalid or expired OTP.'
            })

        attrs['user'] = user
        return attrs

# 5. Reset Password Serializer
class ResetPasswordSerializer(serializers.Serializer):
    email = serializers.EmailField(
        required=True,
        error_messages={
            'required': 'Email is required.',
            'invalid': 'Enter a valid email address.',
            'blank': 'Email cannot be blank.',
            'null': 'Email cannot be null.',
        }
    )

    otp = serializers.CharField(
        max_length=6,
        required=True,
        error_messages={
            'required': 'OTP is required.',
            'blank': 'OTP cannot be blank.',
            'null': 'OTP cannot be null.',
            'max_length': 'OTP must not exceed 6 characters.',
        }
    )

    new_password = serializers.CharField(
        write_only=True,
        required=True,
        error_messages={
            'required': 'New password is required.',
            'blank': 'New password cannot be blank.',
            'null': 'New password cannot be null.',
        }
    )

    def validate(self, attrs):
        email = attrs['email']
        otp = attrs['otp']

        try:
            user = User.objects.get(
                email=email,
                status='Active'
            )
        except User.DoesNotExist:
            raise serializers.ValidationError({
                'active_user_not_found': 'Active user not found.'
            })

        if (
            user.otp != otp
            or getattr(user, 'is_otp_used', False) is True
            or user.otp_expires_at is None
            or user.otp_expires_at <= timezone.now()
        ):
            raise serializers.ValidationError({
                'invalid_otp': 'Invalid or expired password reset OTP.'
            })

        attrs['user'] = user
        return attrs

# 6. User List Query Parameter Validation
class UserListQuerySerializer(serializers.Serializer):

    status = serializers.CharField(
        required=False,
        default='Active',
        error_messages={
            'invalid': 'Invalid status.',
            'blank': 'Status cannot be blank.',
            'null': 'Status cannot be null.',
        }
    )

    date_from = serializers.CharField(
        required=False,
        allow_blank=True,
        error_messages={
            'invalid': 'Invalid date_from.',
            'null': 'date_from cannot be null.',
        }
    )

    date_to = serializers.CharField(
        required=False,
        allow_blank=True,
        error_messages={
            'invalid': 'Invalid date_to.',
            'null': 'date_to cannot be null.',
        }
    )

    profile = serializers.CharField(
        required=False,
        allow_blank=True,
        error_messages={
            'invalid': 'Profile must be a valid string.',
            'null': 'Profile cannot be null.',
        }
    )

    profile_id = serializers.IntegerField(
        required=False,
        min_value=1,
        error_messages={
            'invalid': 'Profile ID must be a valid integer.',
            'null': 'Profile ID cannot be null.',
            'min_value': 'Profile ID must be greater than 0.',
        }
    )

    search = serializers.CharField(
        required=False,
        allow_blank=True,
        error_messages={
            'invalid': 'Search must be a valid string.',
            'null': 'Search cannot be null.',
        }
    )

    gender = serializers.CharField(
        required=False,
        allow_blank=True,
        error_messages={
            'invalid': 'Gender must be a valid string.',
            'null': 'Gender cannot be null.',
        }
    )

    blood_group = serializers.CharField(
        required=False,
        allow_blank=True,
        error_messages={
            'invalid': 'Blood group must be a valid string.',
            'null': 'Blood group cannot be null.',
        }
    )

    nationality = serializers.CharField(
        required=False,
        allow_blank=True,
        error_messages={
            'invalid': 'Nationality must be a valid string.',
            'null': 'Nationality cannot be null.',
        }
    )

    def validate_status(self, value):
        value = value.strip()

        if value.lower() not in ['active', 'inactive']:
            raise serializers.ValidationError(
                'Status must be active or inactive.'
            )

        return value

    def validate_date_from(self, value):
        if value:
            from django.utils.dateparse import parse_date

            if parse_date(value) is None:
                raise serializers.ValidationError(
                    'Invalid date_from. Use YYYY-MM-DD.'
                )

        return value

    def validate_date_to(self, value):
        if value:
            from django.utils.dateparse import parse_date

            if parse_date(value) is None:
                raise serializers.ValidationError(
                    'Invalid date_to. Use YYYY-MM-DD.'
                )

        return value

    def validate(self, data):

        profile = data.get('profile', '').strip()
        profile_id = data.get('profile_id')

        if profile and profile_id is not None:
            raise serializers.ValidationError(
                'Use either profile or profile_id, not both.'
            )

        if profile:
            if not Profile.objects.filter(
                name__iexact=profile
            ).exists():
                raise serializers.ValidationError(
                    'Profile does not exist.'
                )

        if profile_id is not None:
            if not Profile.objects.filter(id=profile_id).exists():
                raise serializers.ValidationError(
                    'Profile does not exist.'
                )

        for field in ['search', 'gender', 'blood_group', 'nationality']:
            if field in data:
                data[field] = data[field].strip()

        return data
    
#7. User Audit Serializer
class UserAuditSerializer(serializers.ModelSerializer):

    profile = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = [
            'id',
            'username',
            'first_name',
            'last_name',
            'profile'
        ]

    def get_profile(self, obj):
        if not obj.profile:
            return None

        return {
            'id': obj.profile.id,
            'role': obj.profile.name,
            'is_default': obj.profile.is_default
        }

#8 UserCommunicationSerializer
class UserCommunicationSerializer(serializers.ModelSerializer):

    id = serializers.IntegerField(required=False)

    email = serializers.EmailField(
        required=False,
        allow_null=True,
        allow_blank=False,
        error_messages={
            'invalid': 'Enter a valid email address.',
            'blank': 'Email cannot be blank.',
            'null': 'Email cannot be null.'
        }
    )

    phone = serializers.CharField(
        required=False,
        allow_null=True,
        allow_blank=False,
        max_length=20,
        error_messages={
            'blank': 'Phone number cannot be blank.',
            'null': 'Phone number cannot be null.',
            'max_length': 'Phone number cannot exceed 20 characters.'
        }
    )

    is_primary = serializers.BooleanField(required=False)

    class Meta:
        model = UserCommunication
        fields = [
            'id',
            'email',
            'phone',
            'is_primary'
        ]

    def validate_email(self, value):
        if value is not None and value != value.lower():
            raise serializers.ValidationError(
                'Email must contain only lowercase letters.'
            )
        return value

    def validate_phone(self, value):
        if value is not None:
            value = value.strip()

            if not value:
                raise serializers.ValidationError(
                    'Phone number cannot be blank.'
                )

            if not value.lstrip('+').isdigit():
                raise serializers.ValidationError(
                    'Phone number must contain only digits and an optional leading +.'
                )

            if len(value.lstrip('+')) < 7:
                raise serializers.ValidationError(
                    'Phone number must contain at least 7 digits.'
                )

        return value

    def validate(self, attrs):

        email = attrs.get(
            'email',
            getattr(self.instance, 'email', None)
        )

        phone = attrs.get(
            'phone',
            getattr(self.instance, 'phone', None)
        )

        if not email and not phone and not attrs.get('id'):
            raise serializers.ValidationError(
                'Please provide an email or phone number.'
            )

        return attrs

#9 UserAddressSerializer
class UserAddressSerializer(serializers.ModelSerializer):

    id = serializers.IntegerField(required=False)

    address_line_1 = serializers.CharField(
        required=True,
        allow_blank=False,
        error_messages={
            'required': 'Address line 1 is required.',
            'blank': 'Address line 1 cannot be blank.'
        }
    )

    address_line_2 = serializers.CharField(
        required=False,
        allow_blank=True,
        allow_null=True
    )

    city = serializers.CharField(
        required=True,
        allow_blank=False,
        error_messages={
            'required': 'City is required.',
            'blank': 'City cannot be blank.'
        }
    )

    state = serializers.CharField(
        required=True,
        allow_blank=False,
        error_messages={
            'required': 'State is required.',
            'blank': 'State cannot be blank.'
        }
    )

    country = serializers.CharField(
        required=True,
        allow_blank=False,
        error_messages={
            'required': 'Country is required.',
            'blank': 'Country cannot be blank.'
        }
    )

    nationality = serializers.CharField(
        required=False,
        allow_null=True,
        allow_blank=True
    )

    postal_code = serializers.CharField(
        required=True,
        allow_blank=False,
        error_messages={
            'required': 'Postal code is required.',
            'blank': 'Postal code cannot be blank.'
        }
    )

    is_primary = serializers.BooleanField(required=False)

    class Meta:
        model = UserAddress
        fields = [
            'id',
            'address_line_1',
            'address_line_2',
            'city',
            'state',
            'country',
            'nationality',
            'postal_code',
            'is_primary'
        ]

    def validate(self, attrs):
        required_fields = [
            'address_line_1',
            'city',
            'state',
            'country',
            'postal_code'
        ]

        for field in required_fields:
            value = attrs.get(field)

            if value is not None and not value.strip():
                raise serializers.ValidationError({
                    field: f'{field.replace("_", " ").title()} cannot be blank.'
                })

        return attrs

#10. User Details Serializer
class UserSerializer(serializers.ModelSerializer):

    profiles_details = serializers.SerializerMethodField()
    communications = serializers.SerializerMethodField()
    addresses = serializers.SerializerMethodField()

    permissions = serializers.SerializerMethodField()

    created_by = UserAuditSerializer(read_only=True)
    modified_by = UserAuditSerializer(read_only=True)

    class Meta:
        model = User
        fields = [
            'id', 'username', 'first_name', 'last_name', 'email',
            'communications', 'addresses', 'permissions',
            'profiles_details',
            'date_of_birth', 'gender',
            'image', 'blood_group', 'emergency_contact_name',
            'emergency_contact_number', 'emergency_contact_relationship',
            'status', 'created_by', 'modified_by',
            'created_at'
        ]

        read_only_fields = [
            'created_by', 'modified_by', 'created_at'
        ]

    def to_representation(self, instance):
        data = super().to_representation(instance)

        if instance.modified_by_id is None:
            data.pop('modified_by', None)

        return data

    def get_profiles_details(self, obj):
        profile = obj.profile

        if not profile:
            return None

        return {
            'id': profile.id,
            'role': profile.name,
            'is_active': profile.status == 'Active',
            'is_default': profile.is_default
        }

    def get_permissions(self, obj):

        permission_ids = set(
            obj.user_permissions.filter(
                content_type__app_label='users'
            ).values_list('id', flat=True)
        )

        if obj.profile_id:
            permission_ids.update(
                obj.profile.permissions.filter(
                    content_type__app_label='users'
                ).values_list('id', flat=True)
            )

        permissions = Permission.objects.filter(
            id__in=permission_ids,
            content_type__app_label='users'
        ).order_by('id')

        return [
            {
                'id': permission.id,
                'code_name': permission.codename,
                'name': permission.name
            }
            for permission in permissions
        ]

    def get_communications(self, obj):

        communications = obj.communications.all().order_by('id')

        result = []

        for communication in communications:
            result.append({
                'id': communication.id,
                'email': communication.email,
                'phone': communication.phone,
                'is_primary': communication.is_primary
            })

        return result

    def get_addresses(self, obj):
        addresses = obj.addresses.all().order_by('id')

        return UserAddressSerializer(
            addresses,
            many=True
        ).data

# UserCreateSerializer
class UserCreateSerializer(serializers.ModelSerializer):

    profiles = serializers.PrimaryKeyRelatedField(
        queryset=Profile.objects.filter(status='Active'),
        source='profile',
        write_only=True,
        required=False,
        error_messages={
            'required': 'Please provide a profile ID.',
            'does_not_exist': 'Profile does not exist or is inactive.',
            'incorrect_type': 'Profile ID must be a valid integer.',
            'null': 'Profile ID cannot be null.'
        }
    )

    email = serializers.EmailField(required=False)

    communications = UserCommunicationSerializer(
        many=True,
        required=False,
        write_only=True,
        allow_empty=False
    )

    addresses = UserAddressSerializer(
        many=True,
        required=False,
        write_only=True,
        allow_empty=False
    )

    permissions = serializers.PrimaryKeyRelatedField(
        source='user_permissions',
        queryset=Permission.objects.all(),
        many=True,
        required=False,
        allow_empty=False,
        error_messages={
            'does_not_exist': 'One or more permissions do not exist.',
            'incorrect_type': 'Permission IDs must be valid integers.',
            'empty': 'At least one permission is required.'
        }
    )

    profiles_details = serializers.SerializerMethodField(read_only=True)

    created_by = UserAuditSerializer(read_only=True)
    modified_by = UserAuditSerializer(read_only=True)

    class Meta:
        model = User
        fields = [
            'id', 'first_name', 'last_name', 'email', 'communications',
            'addresses', 'permissions', 'username',
            'profiles', 'profiles_details',
            'date_of_birth', 'gender',
            'image', 'blood_group', 'emergency_contact_name',
            'emergency_contact_number',
            'emergency_contact_relationship', 'status',
            'created_by', 'modified_by',
            'created_at', 'updated_at'
        ]

        read_only_fields = [
            'created_by', 'modified_by', 'created_at', 'updated_at'
        ]

    def to_internal_value(self, data):
        if not isinstance(data, dict):
            raise serializers.ValidationError(
                'Invalid request data. Expected a JSON object.'
            )

        return super().to_internal_value(data)

    def to_representation(self, instance):
        data = super().to_representation(instance)

        communications = UserCommunication.objects.filter(
            user=instance
        ).order_by('id')

        data['communications'] = [
            {
                'id': communication.id,
                'email': communication.email,
                'phone': communication.phone,
                'is_primary': communication.is_primary
            }
            for communication in communications
        ]

        data['addresses'] = list(
            UserAddress.objects.filter(user=instance)
            .order_by('id')
            .values(
                'id',
                'address_line_1',
                'address_line_2',
                'city',
                'state',
                'country',
                'nationality',
                'postal_code',
                'is_primary'
            )
        )

        if instance.modified_by_id is None:
            data.pop('modified_by', None)

        return data

    def validate_email(self, value):
        if value != value.lower():
            raise serializers.ValidationError(
                'Email must contain only lowercase letters.'
            )

        if User.objects.filter(email__iexact=value).exists():
            raise serializers.ValidationError(
                'A user with this email already exists.'
            )

        if UserCommunication.objects.filter(
            email__iexact=value
        ).exists():
            raise serializers.ValidationError(
                'This email is already registered.'
            )

        return value

    def validate_communications(self, value):

        emails = [
            item.get('email')
            for item in value
            if item.get('email')
        ]

        phones = [
            item.get('phone')
            for item in value
            if item.get('phone')
        ]

        if len(emails) != len(set(emails)):
            raise serializers.ValidationError(
                'Duplicate emails are not allowed.'
            )

        if len(phones) != len(set(phones)):
            raise serializers.ValidationError(
                'Duplicate phone numbers are not allowed.'
            )

        primary_communications = [
            item for item in value
            if item.get('is_primary') is True
        ]

        if len(primary_communications) > 1:
            raise serializers.ValidationError(
                'Only one primary communication is allowed.'
            )

        for item in value:

            email = item.get('email')
            phone = item.get('phone')

            if not email and not phone:
                raise serializers.ValidationError(
                    'Provide an email or phone number in each communication.'
                )

            if email:

                if email != email.lower():
                    raise serializers.ValidationError(
                        'All emails must contain only lowercase letters.'
                    )

                if User.objects.filter(email__iexact=email).exists():
                    raise serializers.ValidationError(
                        f'The email {email} is already registered.'
                    )

                if UserCommunication.objects.filter(
                    email__iexact=email
                ).exists():
                    raise serializers.ValidationError(
                        f'The email {email} is already registered.'
                    )

            if phone:

                phone = phone.strip()

                if not phone.lstrip('+').isdigit():
                    raise serializers.ValidationError(
                        'Phone numbers must contain only digits and an optional leading +.'
                    )

                if len(phone.lstrip('+')) < 7:
                    raise serializers.ValidationError(
                        'Phone number must contain at least 7 digits.'
                    )

                if UserCommunication.objects.filter(
                    phone=phone
                ).exists():
                    raise serializers.ValidationError(
                        f'The phone number {phone} is already registered.'
                    )

        if not emails:
            raise serializers.ValidationError(
                'At least one Email communication is required.'
            )

        if not phones:
            raise serializers.ValidationError(
                'At least one Phone communication is required.'
            )

        return value

    def validate(self, attrs):
        errors = {}

        profile = attrs.get('profile')

        if not profile:
            errors['profiles'] = [
                'Please provide a profile ID.'
            ]

        communications = attrs.get('communications')

        if not communications:
            errors['communications'] = [
                'This field is required.'
            ]
        else:
            email_records = [
                item for item in communications
                if item.get('email')
            ]

            primary_communications = [
                item for item in communications
                if item.get('is_primary') is True
            ]

            if primary_communications:
                primary_communication = primary_communications[0]

                if not primary_communication.get('email'):
                    errors['communications'] = [
                        'Primary communication must contain an email address.'
                    ]
                    primary_email = None
                else:
                    primary_email = primary_communication['email']

            else:
                primary_email = email_records[0]['email']

                for item in communications:
                    if item.get('email') == primary_email:
                        item['is_primary'] = True
                        break

            email = attrs.get('email')

            if primary_email:
                if email and email != primary_email:
                    errors['email'] = [
                        'Email must match the primary communication email.'
                    ]
                else:
                    attrs['email'] = primary_email

        if not attrs.get('addresses'):
            errors['addresses'] = [
                'This field is required.'
            ]

        
        if profile and not profile.permissions.exists():

            if not attrs.get('user_permissions'):
                errors['permissions'] = [
                    'Please provide at least one permission ID.'
                ]

        if errors:
            raise serializers.ValidationError(errors)

        return attrs
    def get_profiles_details(self, obj):
        profile = obj.profile

        if not profile:
            return None

        return {
            'id': profile.id,
            'role': profile.name,
            'is_active': profile.status == 'Active',
            'is_default': profile.is_default
        }

    @transaction.atomic
    def create(self, validated_data):

        profile = validated_data.pop('profile')
        communications = validated_data.pop('communications')
        addresses = validated_data.pop('addresses')

        permissions = validated_data.pop(
        'user_permissions',
        []
    )

    # Lock Profile to prevent simultaneous first-user permission assignment.
        profile = Profile.objects.select_for_update().get(
            pk=profile.pk
        )

        # Get existing Profile permissions.
        profile_permissions = list(
            profile.permissions.all()
        )

        # First user: assign submitted permissions to Profile.
        if not profile_permissions:

            if not permissions:
                raise serializers.ValidationError({
                    'permissions': [
                        'Please provide at least one permission ID.'
                    ]
                })

            profile.permissions.set(permissions)

            profile_permissions = list(
                profile.permissions.all()
            )

        # Combine Profile permissions with individually submitted permissions.
        combined_permissions = {
            permission.id: permission
            for permission in profile_permissions
        }

        for permission in permissions:
            combined_permissions[permission.id] = permission

        email_records = [
            item for item in communications
            if item.get('email')
        ]

        primary_communication = next(
            (
                item for item in communications
                if item.get('is_primary') is True
            ),
            None
        )

        if primary_communication:
            primary_email = primary_communication['email']
        else:
            primary_email = email_records[0]['email']

        validated_data['email'] = primary_email

        validated_data['profile'] = profile
        validated_data['profiles'] = profile.profile_data

        validated_data['status'] = (
            validated_data.get('status') or 'Active'
        )

        email_prefix = primary_email.split('@')[0]
        default_password = f'{email_prefix}@123'

        user = User(**validated_data)
        user.set_password(default_password)
        user.save()

        # Assign Profile + individual permissions to user.
        user.user_permissions.set(
            list(combined_permissions.values())
        )

        # Create one record for each communication object.
        for communication_data in communications:

            UserCommunication.objects.create(
                user=user,
                email=communication_data.get('email'),
                phone=(
                    communication_data.get('phone').strip()
                    if communication_data.get('phone')
                    else None
                ),
                is_primary=communication_data.get(
                    'is_primary',
                    False
                )
            )

        # Create addresses
        for index, address_data in enumerate(addresses):

            address_data.pop('id', None)
            address_data.pop('is_primary', None)

            UserAddress.objects.create(
                user=user,
                is_primary=(index == 0),
                **address_data
            )

        try:
            send_mail(
                subject='Welcome to Our Platform',
                message=(
                    'Hello,\n\n'
                    'Welcome! Your account has been created successfully.\n'
                    f'Your default password is: {default_password}\n\n'
                    'Thank you for joining us.'
                ),
                from_email=None,
                recipient_list=[user.email],
                fail_silently=True,
            )
        except Exception:
            pass

        return user

#11. User Update Serializer
class UserUpdateSerializer(serializers.ModelSerializer):

    profiles = serializers.PrimaryKeyRelatedField(
        source='profile',
        queryset=Profile.objects.filter(status='Active'),
        required=False,
        allow_null=False,
        error_messages={
            'does_not_exist': 'Profile does not exist or is inactive.',
            'incorrect_type': 'Profile ID must be a valid integer.',
            'null': 'Profile ID cannot be null.'
        }
    )

    password = serializers.CharField(
        required=False,
        write_only=True,
        allow_blank=False,
        allow_null=False,
        error_messages={
            'blank': 'Password cannot be blank.',
            'null': 'Password cannot be null.'
        }
    )

    action = serializers.CharField(
        required=False,
        allow_blank=False,
        allow_null=False,
        write_only=True,
        error_messages={
            'blank': 'Action cannot be blank.',
            'null': 'Action cannot be null.'
        }
    )

    email = serializers.EmailField(
        required=False,
        error_messages={
            'invalid': 'Enter a valid email address.',
            'blank': 'Email cannot be blank.',
            'null': 'Email cannot be null.'
        }
    )

    communications = UserCommunicationSerializer(
        many=True,
        required=False,
        write_only=True,
        allow_empty=True
    )

    addresses = UserAddressSerializer(
        many=True,
        required=False,
        write_only=True,
        allow_empty=True
    )

    created_by = UserAuditSerializer(read_only=True)
    modified_by = UserAuditSerializer(read_only=True)

    class Meta:
        model = User
        fields = [
            'id', 'first_name', 'last_name', 'email', 'communications',
            'addresses', 'username',
            'profiles', 'password', 'action',
            'date_of_birth', 'gender',
            'image', 'blood_group', 'emergency_contact_name',
            'emergency_contact_number', 'emergency_contact_relationship',
            'status',
            'created_by', 'modified_by',
            'created_at', 'updated_at'
        ]

        read_only_fields = [
            'created_by', 'modified_by', 'created_at', 'updated_at'
        ]


    def get_profile_name(self, user):
        profile = getattr(user, 'profile', None)

        return (
            profile.name.strip().lower()
            if profile and profile.name
            else ''
        )

    def is_super_admin(self, user):
        return self.get_profile_name(user) == 'super admin'

    def is_admin(self, user):
        return self.get_profile_name(user) == 'admin'

    def has_dynamic_permission(self, user, codename):

        if self.is_super_admin(user):
            return True

        profile = getattr(user, 'profile', None)

        if not profile:
            return False

        return profile.permissions.filter(
            codename=codename,
            content_type__app_label='users'
        ).exists()


    def get_communication_types(self, item, instance=None):

        types = []

        communication_id = item.get('id')

        if communication_id and instance:

            communication = UserCommunication.objects.filter(
                id=communication_id,
                user=instance
            ).first()

            if communication:

                if communication.email:
                    types.append('Email')

                if communication.phone:
                    types.append('Phone')

        if item.get('email') and 'Email' not in types:
            types.append('Email')

        if item.get('phone') and 'Phone' not in types:
            types.append('Phone')

        return types

    def get_communication_email(self, item, instance=None):

        if item.get('email'):
            return item.get('email')

        communication_id = item.get('id')

        if communication_id and instance:

            communication = UserCommunication.objects.filter(
                id=communication_id,
                user=instance
            ).first()

            if communication:
                return communication.email

        return None

    # --------------------------------------------------
    # ACTION VALIDATION
    # --------------------------------------------------

    def validate_action(self, value):

        if value != 'delete':
            raise serializers.ValidationError(
                'Invalid action. Only "delete" is allowed.'
            )

        return value

    # --------------------------------------------------
    # REQUEST DATA VALIDATION
    # --------------------------------------------------

    def validate_request_data(self, data):

        if not isinstance(data, dict):
            raise serializers.ValidationError(
                'Invalid request data. Expected a JSON object.'
            )

        allowed_fields = set(self.fields.keys())
        invalid_fields = set(data.keys()) - allowed_fields

        if invalid_fields:
            raise serializers.ValidationError({
                field: 'This field is not allowed.'
                for field in invalid_fields
            })

        return data

    # --------------------------------------------------
    # MAIN VALIDATION
    # --------------------------------------------------

    def validate(self, attrs):

        request = self.context.get('request')

        if request and self.instance:

            logged_in_user = request.user

            is_super_admin = self.is_super_admin(logged_in_user)
            is_admin = self.is_admin(logged_in_user)

            logged_in_profile_name = self.get_profile_name(
                logged_in_user
            )

            target_profile_name = self.get_profile_name(
                self.instance
            )

            # ------------------------------------------
            # 1. PROTECT SUPER ADMIN ACCOUNT
            # ------------------------------------------

            if not is_super_admin:

                if target_profile_name == 'super admin':

                    restricted_fields = [
                        'email',
                        'communications',
                        'profiles'
                    ]

                    errors = {}

                    for field in restricted_fields:

                        if field in self.initial_data:
                            errors[field] = (
                                'You do not have permission to change '
                                'Super Admin account details.'
                            )

                    if errors:
                        raise serializers.ValidationError(errors)

                # --------------------------------------
                # 2. PROTECT ADMIN ACCOUNT
                # --------------------------------------

                elif (
                    target_profile_name == 'admin'
                    and not is_admin
                ):

                    restricted_fields = [
                        'email',
                        'communications',
                        'profiles'
                    ]

                    errors = {}

                    for field in restricted_fields:

                        if field in self.initial_data:
                            errors[field] = (
                                'You do not have permission to change '
                                'Admin account details.'
                            )

                    if errors:
                        raise serializers.ValidationError(errors)

                # --------------------------------------
                # 3. MANAGER / TEAM LEADER / DEVELOPER
                # --------------------------------------

                elif logged_in_profile_name in [
                    'manager',
                    'team leader',
                    'developer'
                ]:

                    errors = {}

                    if 'email' in self.initial_data:
                        errors['email'] = (
                            'You do not have permission to change email.'
                        )

                    if 'profiles' in self.initial_data:
                        errors['profiles'] = (
                            'You do not have permission to change profile.'
                        )

                    # Allow phone updates, but block email changes
                    # and primary-status changes on email records.
                    if 'communications' in attrs:

                        for item in attrs['communications']:

                            communication_id = item.get('id')

                            communication = None

                            if communication_id:
                                communication = (
                                    UserCommunication.objects.filter(
                                        id=communication_id,
                                        user=self.instance
                                    ).first()
                                )

                            is_email_record = bool(
                                communication and communication.email
                            )

                            if item.get('email'):
                                is_email_record = True

                            if is_email_record and (
                                'email' in item
                                or 'is_primary' in item
                            ):
                                errors['communications'] = (
                                    'You do not have permission to change '
                                    'email communication or its primary status.'
                                )
                                break

                    if errors:
                        raise serializers.ValidationError(errors)

                # --------------------------------------
                # 4. PROFILE ASSIGNMENT RESTRICTION
                # --------------------------------------

                requested_profile = attrs.get('profile')

                if requested_profile:

                    requested_profile_name = (
                        requested_profile.name.strip().lower()
                    )

                    if (
                        is_admin
                        and requested_profile_name == 'super admin'
                    ):
                        raise serializers.ValidationError({
                            'profiles': (
                                'Admin cannot assign Super Admin profile.'
                            )
                        })

                    if (
                        not is_admin
                        and requested_profile_name in [
                            'admin',
                            'super admin'
                        ]
                    ):
                        raise serializers.ValidationError({
                            'profiles': (
                                'Only Admin or Super Admin can assign '
                                'this profile.'
                            )
                        })

            # ------------------------------------------
            # 5. PASSWORD PERMISSION
            # ------------------------------------------

            is_own_data = (
                logged_in_user.pk == self.instance.pk
            )

            if (
                'password' in self.initial_data
                and not is_own_data
                and not self.has_dynamic_permission(
                    logged_in_user,
                    'change_user'
                )
            ):
                raise serializers.ValidationError({
                    'password': (
                        'You do not have permission to change '
                        'another user password.'
                    )
                })

        # ----------------------------------------------
        # 6. PRIMARY COMMUNICATION VALIDATION
        # ----------------------------------------------

        communication_items = attrs.get('communications', [])

        primary_communication_types = []

        for item in communication_items:

            if item.get('is_primary') is True:

                communication_types = self.get_communication_types(
                    item,
                    self.instance
                )

                if not communication_types:
                    raise serializers.ValidationError({
                        'communications': (
                            'Email or phone number is required '
                            'for primary communication.'
                        )
                    })

                primary_communication_types.extend(
                    communication_types
                )

        if len(primary_communication_types) != len(
            set(primary_communication_types)
        ):
            raise serializers.ValidationError({
                'communications': (
                    'Only one primary Email and one primary Phone '
                    'are allowed.'
                )
            })

        # ----------------------------------------------
        # 7. PRIMARY ADDRESS VALIDATION
        # ----------------------------------------------

        if 'addresses' in attrs:

            primary_addresses = [
                item for item in attrs['addresses']
                if item.get('is_primary') is True
            ]

            if len(primary_addresses) > 1:
                raise serializers.ValidationError({
                    'addresses': 'Only one primary address is allowed.'
                })

        # ----------------------------------------------
        # 8. PRIMARY EMAIL VALIDATION
        # ----------------------------------------------

        if 'email' in attrs and 'communications' in attrs:

            primary_email = next(
                (
                    self.get_communication_email(
                        item,
                        self.instance
                    )
                    for item in communication_items
                    if (
                        item.get('is_primary') is True
                        and 'Email' in self.get_communication_types(
                            item,
                            self.instance
                        )
                    )
                ),
                None
            )

            if primary_email and primary_email != attrs['email']:
                raise serializers.ValidationError({
                    'email': (
                        'Email must match the primary email '
                        'in the communications list.'
                    )
                })

        # ----------------------------------------------
        # 9. COMMUNICATION AND ADDRESS ID VALIDATION
        # ----------------------------------------------

        if self.instance:

            communication_ids = {
                item.get('id')
                for item in communication_items
                if item.get('id')
            }

            existing_ids = set(
                UserCommunication.objects.filter(
                    user=self.instance,
                    id__in=communication_ids
                ).values_list('id', flat=True)
            )

            invalid_ids = communication_ids - existing_ids

            if invalid_ids:
                raise serializers.ValidationError({
                    'communications': (
                        f'Communication IDs {sorted(invalid_ids)} '
                        'do not exist for this user.'
                    )
                })

            address_ids = {
                item.get('id')
                for item in attrs.get('addresses', [])
                if item.get('id')
            }

            existing_address_ids = set(
                UserAddress.objects.filter(
                    user=self.instance,
                    id__in=address_ids
                ).values_list('id', flat=True)
            )

            invalid_address_ids = address_ids - existing_address_ids

            if invalid_address_ids:
                raise serializers.ValidationError({
                    'addresses': (
                        f'Address IDs {sorted(invalid_address_ids)} '
                        'do not exist for this user.'
                    )
                })

            for item in attrs.get('addresses', []):

                if (
                    item.get('is_primary') is True
                    and item.get('id')
                ):

                    current_address = UserAddress.objects.filter(
                        id=item['id'],
                        user=self.instance
                    ).first()

                    if current_address and current_address.is_primary:
                        raise serializers.ValidationError({
                            'addresses': 'This address is already primary.'
                        })

        # ----------------------------------------------
        # 10. DUPLICATE COMMUNICATION EMAIL VALIDATION
        # ----------------------------------------------

        communication_emails = [
            item.get('email')
            for item in communication_items
            if item.get('email')
        ]

        if len(communication_emails) != len(
            set(email.lower() for email in communication_emails)
        ):
            raise serializers.ValidationError({
                'communications': (
                    'Duplicate email addresses are not allowed.'
                )
            })

        return attrs

    # --------------------------------------------------
    # EMAIL VALIDATION
    # --------------------------------------------------

    def validate_email(self, value):

        if value != value.lower():
            raise serializers.ValidationError(
                'Email must contain only lowercase letters.'
            )

        queryset = User.objects.filter(email__iexact=value)

        if self.instance:
            queryset = queryset.exclude(pk=self.instance.pk)

        if queryset.exists():
            raise serializers.ValidationError(
                'A user with this email already exists.'
            )

        communication_queryset = UserCommunication.objects.filter(
            email__iexact=value
        )

        if self.instance:
            communication_queryset = communication_queryset.exclude(
                user_id=self.instance.pk
            )

        if communication_queryset.exists():
            raise serializers.ValidationError(
                'This email is already registered.'
            )

        return value

    # --------------------------------------------------
    # CHECK ACTUAL CHANGES
    # --------------------------------------------------

    def has_changes(self, instance, validated_data):

        request = self.context.get('request')
        is_put = bool(request and request.method == 'PUT')

        for field, value in validated_data.items():

            if field in ['communications', 'addresses', 'action']:
                continue

            if field == 'password':
                if not instance.check_password(value):
                    return True
                continue

            if field == 'profile':
                if instance.profile_id != value.pk:
                    return True
                continue

            if getattr(instance, field) != value:
                return True

        communications = validated_data.get(
            'communications',
            serializers.empty
        )

        if communications is not serializers.empty:

            retained_communication_ids = set()

            for item in communications:

                communication_id = item.get('id')

                if communication_id:

                    communication = UserCommunication.objects.get(
                        id=communication_id,
                        user=instance
                    )

                    retained_communication_ids.add(communication_id)

                    email = item.get('email')
                    phone = item.get('phone')
                    is_primary = item.get(
                        'is_primary',
                        serializers.empty
                    )

                    if (
                        email is not None
                        and communication.email != email
                    ):
                        return True

                    if phone is not None:

                        if communication.phone is None:
                            return True

                        if communication.phone != phone.strip():
                            return True

                    if (
                        is_primary is not serializers.empty
                        and communication.is_primary != is_primary
                    ):
                        return True

                    if (
                        communication.email is not None
                        and item.get('phone')
                    ):
                        return True

                    if (
                        communication.phone is not None
                        and item.get('email')
                    ):
                        return True

                else:

                    if item.get('email') or item.get('phone'):
                        return True

            if is_put:

                existing_communication_ids = set(
                    UserCommunication.objects.filter(
                        user=instance
                    ).values_list('id', flat=True)
                )

                if existing_communication_ids - retained_communication_ids:
                    return True

        addresses = validated_data.get(
            'addresses',
            serializers.empty
        )

        if addresses is not serializers.empty:

            retained_address_ids = set()

            for address_data in addresses:

                address_data = dict(address_data)
                address_id = address_data.get('id')

                if address_id:

                    address = UserAddress.objects.get(
                        id=address_id,
                        user=instance
                    )

                    retained_address_ids.add(address_id)

                    for field, value in address_data.items():

                        if field == 'id':
                            continue

                        if getattr(address, field) != value:
                            return True

                else:
                    return True

            if is_put:

                existing_address_ids = set(
                    UserAddress.objects.filter(
                        user=instance
                    ).values_list('id', flat=True)
                )

                if existing_address_ids - retained_address_ids:
                    return True

        return False

    # --------------------------------------------------
    # UPDATE
    # --------------------------------------------------

    @transaction.atomic
    def update(self, instance, validated_data):

        request = self.context.get('request')
        is_put = bool(request and request.method == 'PUT')

        profile = validated_data.pop(
            'profile',
            serializers.empty
        )

        password = validated_data.pop('password', None)
        validated_data.pop('action', None)

        communications = validated_data.pop(
            'communications',
            serializers.empty
        )

        addresses = validated_data.pop(
            'addresses',
            serializers.empty
        )

        old_primary_email = instance.email

        if profile is not serializers.empty:
            instance.profile = profile
            instance.profiles = profile.profile_data

        if password:
            instance.set_password(password)

        for attr, value in validated_data.items():
            setattr(instance, attr, value)

        instance.save()

        # ----------------------------------------------
        # UPDATE COMMUNICATIONS
        # ----------------------------------------------

        if communications is not serializers.empty:

            false_communications = []
            true_communications = []
            retained_communication_ids = set()

            for item in communications:

                item = dict(item)

                communication_id = item.pop('id', None)

                is_primary = item.pop(
                    'is_primary',
                    serializers.empty
                )

                records_to_process = []

                if communication_id:

                    communication = UserCommunication.objects.get(
                        id=communication_id,
                        user=instance
                    )

                    retained_communication_ids.add(communication.id)

                    if communication.email is not None:

                        if 'email' in item:
                            communication.email = item['email']

                        communication.save()

                        records_to_process.append(
                            (communication, 'Email')
                        )

                        if item.get('phone'):

                            phone_communication = UserCommunication.objects.create(
                                user=instance,
                                email=None,
                                phone=item['phone'].strip(),
                                is_primary=False
                            )

                            retained_communication_ids.add(
                                phone_communication.id
                            )

                            records_to_process.append(
                                (phone_communication, 'Phone')
                            )

                    elif communication.phone is not None:

                        if 'phone' in item:
                            communication.phone = item['phone'].strip()

                        communication.save()

                        records_to_process.append(
                            (communication, 'Phone')
                        )

                        if item.get('email'):

                            email_communication = UserCommunication.objects.create(
                                user=instance,
                                email=item['email'],
                                phone=None,
                                is_primary=False
                            )

                            retained_communication_ids.add(
                                email_communication.id
                            )

                            records_to_process.append(
                                (email_communication, 'Email')
                            )

                    else:
                        raise serializers.ValidationError({
                            'communications': (
                                'Existing communication record has no email or phone.'
                            )
                        })

                else:

                    email = item.get('email')
                    phone = item.get('phone')

                    if email:

                        email_communication = UserCommunication.objects.create(
                            user=instance,
                            email=email,
                            phone=None,
                            is_primary=False
                        )

                        retained_communication_ids.add(
                            email_communication.id
                        )

                        records_to_process.append(
                            (email_communication, 'Email')
                        )

                    if phone:

                        phone_communication = UserCommunication.objects.create(
                            user=instance,
                            email=None,
                            phone=phone.strip(),
                            is_primary=False
                        )

                        retained_communication_ids.add(
                            phone_communication.id
                        )

                        records_to_process.append(
                            (phone_communication, 'Phone')
                        )

                for communication, communication_type in records_to_process:

                    if is_primary is False:

                        communication.is_primary = False
                        false_communications.append(communication)

                    elif is_primary is True:

                        true_communications.append(
                            (communication, communication_type)
                        )

            for communication in false_communications:

                communication.is_primary = False
                communication.save()

            for communication, communication_type in true_communications:

                if communication_type == 'Email':

                    current_primaries = UserCommunication.objects.filter(
                        user=instance,
                        is_primary=True,
                        email__isnull=False
                    ).exclude(id=communication.id)

                else:

                    current_primaries = UserCommunication.objects.filter(
                        user=instance,
                        is_primary=True,
                        phone__isnull=False
                    ).exclude(id=communication.id)

                for current_primary in current_primaries:

                    current_primary.is_primary = False
                    current_primary.save()

                communication.is_primary = True
                communication.save()


            # PUT: remove communication records not supplied.
            if is_put:

                UserCommunication.objects.filter(
                    user=instance
                ).exclude(
                    id__in=retained_communication_ids
                ).delete()
            
            # Ensure one primary email exists.
            primary_email_record = UserCommunication.objects.filter(
                user=instance,
                email__isnull=False,
                is_primary=True
            ).first()

            if not primary_email_record:

                fallback_email_record = UserCommunication.objects.filter(
                    user=instance,
                    email__isnull=False,
                    id__in=retained_communication_ids
                ).order_by('id').first()

                if fallback_email_record:

                    # Clear conflicting primary records first.
                    UserCommunication.objects.filter(
                        user=instance,
                        is_primary=True
                    ).exclude(
                        id=fallback_email_record.id
                    ).update(is_primary=False)

                    fallback_email_record.is_primary = True
                    fallback_email_record.save(
                        update_fields=['is_primary']
                    )

                    primary_email_record = fallback_email_record


            if not primary_email_record:
                raise serializers.ValidationError({
                    'communications': (
                        'Primary Email communication record does not exist.'
                    )
                })

            if not primary_email_record.email:
                raise serializers.ValidationError({
                    'communications': (
                        'Primary Email communication must have an email address.'
                    )
                })

            instance.email = primary_email_record.email

            if old_primary_email != primary_email_record.email:

                new_password = (
                    f"{primary_email_record.email.split('@')[0]}@123"
                )

                instance.set_password(new_password)

            instance.save(update_fields=['email', 'password'])


        elif 'email' in self.initial_data:

            primary_email_record = UserCommunication.objects.filter(
                user=instance,
                email__isnull=False,
                is_primary=True
            ).first()

            if not primary_email_record:

                raise serializers.ValidationError({
                    'email': (
                        'Primary Email communication record does not exist.'
                    )
                })

            primary_email_record.email = instance.email

            primary_email_record.save(
                update_fields=['email']
            )

            new_password = f"{instance.email.split('@')[0]}@123"

            instance.set_password(new_password)

            instance.save(
                update_fields=['password']
            )

        # ----------------------------------------------
        # UPDATE ADDRESSES
        # ----------------------------------------------

        if addresses is not serializers.empty:

            false_addresses = []
            true_addresses = []
            retained_address_ids = set()

            for address_data in addresses:

                address_data = dict(address_data)

                address_id = address_data.pop('id', None)

                is_primary = address_data.pop(
                    'is_primary',
                    serializers.empty
                )

                if address_id:

                    address = UserAddress.objects.get(
                        id=address_id,
                        user=instance
                    )

                    retained_address_ids.add(address.id)

                    for field, value in address_data.items():
                        setattr(address, field, value)

                else:

                    address = UserAddress.objects.create(
                        user=instance,
                        is_primary=False,
                        **address_data
                    )

                    retained_address_ids.add(address.id)

                if is_primary is not serializers.empty:

                    if is_primary is False:
                        false_addresses.append(address)

                    elif is_primary is True:
                        true_addresses.append(address)

                else:
                    address.save()

            # PUT: remove addresses not supplied.
            if is_put:

                UserAddress.objects.filter(
                    user=instance
                ).exclude(
                    id__in=retained_address_ids
                ).delete()

            # Remove old primary address.
            if true_addresses:

                UserAddress.objects.filter(
                    user=instance,
                    is_primary=True
                ).exclude(
                    id__in=[
                        address.id
                        for address in true_addresses
                    ]
                ).update(is_primary=False)

            # Save explicitly false addresses.
            for address in false_addresses:

                address.is_primary = False
                address.save()

            # Set new primary address.
            for address in true_addresses:

                address.is_primary = True
                address.save()

        return instance

#12. Client List Query Parameter Validation
class ClientListQuerySerializer(serializers.Serializer):

    status = serializers.CharField(
        required=False,
        default='Active',
        error_messages={
            'invalid': 'Status must be a valid string.',
            'blank': 'Status cannot be blank.',
            'null': 'Status cannot be null.'
        }
    )

    date_from = serializers.CharField(
        required=False,
        allow_blank=True,
        error_messages={
            'invalid': 'date_from must be a valid string.',
            'null': 'date_from cannot be null.'
        }
    )

    date_to = serializers.CharField(
        required=False,
        allow_blank=True,
        error_messages={
            'invalid': 'date_to must be a valid string.',
            'null': 'date_to cannot be null.'
        }
    )

    def validate_status(self, value):
        value = value.strip()

        if value.lower() not in ['active', 'inactive']:
            raise serializers.ValidationError(
                'Status must be active or inactive.'
            )

        return value

    def validate_date_from(self, value):
        if value and parse_date(value) is None:
            raise serializers.ValidationError(
                'Invalid date_from. Use YYYY-MM-DD.'
            )

        return value

    def validate_date_to(self, value):
        if value and parse_date(value) is None:
            raise serializers.ValidationError(
                'Invalid date_to. Use YYYY-MM-DD.'
            )

        return value

#13. Client Serializer
class ClientSerializer(serializers.ModelSerializer):

    class Meta:
        model = Client
        fields = '__all__'

    def to_internal_value(self, data):

        if not hasattr(data, 'keys'):
            raise serializers.ValidationError({
                'detail': 'Request data must be a JSON object.'
            })

        valid_fields = set(self.fields.keys())
        invalid_fields = set(data.keys()) - valid_fields

        if invalid_fields:
            errors = {
                field: ['This is not a valid field. Please provide a valid field name.']
                for field in invalid_fields
            }

            raise serializers.ValidationError(errors)

        return super().to_internal_value(data)

#14. New Client Serializer using User model
class UserClientSerializer(serializers.ModelSerializer):

    address = serializers.SerializerMethodField()
    country = serializers.SerializerMethodField()
    contact_no = serializers.SerializerMethodField()

    email_id = serializers.EmailField(
        source='email',
        required=True,
        error_messages={
            'required': 'Email is required.',
            'invalid': 'Enter a valid email address.',
            'blank': 'Email cannot be blank.',
            'null': 'Email cannot be null.'
        }
    )

    profiles = serializers.SerializerMethodField()

    created_by = UserAuditSerializer(read_only=True)
    modified_by = UserAuditSerializer(read_only=True)

    class Meta:
        model = User
        fields = [
            'id',
            'first_name',
            'last_name',
            'address',
            'country',
            'contact_no',
            'email_id',
            'status',
            'profiles',
            'created_by',
            'modified_by',
            'created_at',
            'updated_at'
        ]

        read_only_fields = [
            'id',
            'created_by',
            'modified_by',
            'created_at',
            'updated_at'
        ]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        if self.instance is not None:
            self.fields['email_id'].required = False

    def get_address(self, obj):
        address = obj.addresses.filter(
            is_primary=True
        ).first()

        if not address:
            return None

        address_parts = [
            address.address_line_1,
            address.address_line_2,
            address.city,
            address.state,
            address.country,
            address.postal_code
        ]

        return ', '.join(
            part for part in address_parts if part
        )

    def get_country(self, obj):
        address = obj.addresses.filter(
            is_primary=True
        ).first()

        return address.country if address else None

    def get_contact_no(self, obj):
        communication = obj.communications.filter(
            is_primary=True
        ).first()

        return communication.phone if communication else None

    def get_profiles(self, obj):
        profile = getattr(obj, 'profile', None)

        if not profile:
            return None

        return {
            'id': profile.id,
            'role': profile.name.lower(),
            'is_active': profile.status == 'Active',
            'is_default': profile.is_default
        }

    def validate(self, attrs):

        request = self.context.get('request')

        if request and self.instance:

            profile = getattr(request.user, 'profile', None)

            has_change_permission = (
                profile.permissions.filter(
                    codename='change_user',
                    content_type__app_label='users'
                ).exists()
                if profile else False
            )

            is_own_data = request.user.pk == self.instance.pk

            if is_own_data and not has_change_permission:

                restricted_fields = {
                    'email_id': 'Email',
                    'status': 'Status',
                    'profiles': 'Profile'
                }

                errors = {}

                for field, field_name in restricted_fields.items():
                    if field in self.initial_data:
                        errors[field] = (
                            f'You cannot change your own {field_name}. '
                        )

                if errors:
                    raise serializers.ValidationError(errors)

        return attrs

    def validate_email_id(self, value):
        if value != value.lower():
            raise serializers.ValidationError(
                'Email must contain only lowercase letters.'
            )

        queryset = User.objects.filter(email__iexact=value)

        if self.instance:
            queryset = queryset.exclude(pk=self.instance.pk)

        if queryset.exists():
            raise serializers.ValidationError(
                'A user with this email already exists.'
            )

        communication_queryset = UserCommunication.objects.filter(
            email__iexact=value
        )

        if self.instance:
            communication_queryset = communication_queryset.exclude(
                user_id=self.instance.pk
            )

        if communication_queryset.exists():
            raise serializers.ValidationError(
                'This email is already registered.'
            )

        return value

    @transaction.atomic
    def update(self, instance, validated_data):
        email = validated_data.pop('email', serializers.empty)

        instance = super().update(instance, validated_data)

        if email is not serializers.empty:
            primary_communication = UserCommunication.objects.filter(
                user=instance,
                is_primary=True
            ).first()

            if not primary_communication:
                raise serializers.ValidationError({
                    'email_id': 'Primary communication record does not exist.'
                })

            primary_communication.email = email
            primary_communication.save(update_fields=['email'])

        return instance

#15. Project Client Details Serializer
class ProjectClientSerializer(serializers.ModelSerializer):
    email = serializers.EmailField(
        source='email_id',
        read_only=True
    )

    class Meta:
        model = Client
        fields = ['id', 'first_name', 'last_name', 'email']

#16. Client Details Field
class ClientDetailsField(serializers.PrimaryKeyRelatedField):

    def to_representation(self, value):
        return ProjectClientSerializer(value).data

# 17. User Client Details Serializer
class UserClientDetailsSerializer(serializers.ModelSerializer):

    class Meta:
        model = User
        fields = ['id', 'first_name', 'last_name', 'email']

#18. User Client Details Field
class UserClientDetailsField(serializers.PrimaryKeyRelatedField):

    def use_pk_only_optimization(self):
        return False

    def to_representation(self, value):
        return UserClientDetailsSerializer(value).data

#19. Project User Details Serializer
class ProjectUserSerializer(serializers.ModelSerializer):
    role = serializers.CharField(source='profile.name', read_only=True)

    class Meta:
        model = User
        fields = [
            'id',
            'username',
            'first_name',
            'last_name',
            'email',
            'role'
        ]

#20. Project Attachment Serializer
class ProjectAttachmentSerializer(serializers.ModelSerializer):

    attachment = serializers.SerializerMethodField()

    uploaded_by = ProjectUserSerializer(
        read_only=True,
        allow_null=True
    )

    class Meta:
        model = ProjectAttachment
        fields = [
            'id', 'project', 'task', 'attachment', 'uploaded_by', 'uploaded_at'
        ]
        extra_kwargs = {
            'project': {'required': False, 'allow_null': True},
            'task': {'required': False, 'allow_null': True}
        }

    def get_attachment(self, obj):

        if obj.attachment:
            request = self.context.get('request')

            if request:
                return request.build_absolute_uri(obj.attachment.url)

            return obj.attachment.url

        return None

#21. Send Project Creation Email Notification to Client
def send_client_project_email(project):

    client = project.client or project.user_client

    if not client:
        return

    client_email = (
        getattr(client, 'email_id', None)
        or getattr(client, 'email', None)
    )

    if not client_email:
        return

    manager = project.assigned_manager

    if manager:
        manager_name = f"{manager.first_name} {manager.last_name}".strip()
        manager_email = manager.email or "Not available"
    else:
        manager_name = "Not assigned"
        manager_email = "Not available"

    subject = "New Project Created"

    message = (
        f"Hello {client.first_name or 'Client'},\n\n"
        f"A new project has been created for you.\n\n"
        f"Project Title: {project.project_title}\n"
        f"Project Status: {project.project_status_master.name if project.project_status_master else 'Not provided'}\n"
        f"Description: {project.description or 'Not provided'}\n\n"
        f"Assigned Manager: {manager_name}\n"
        f"Manager Email: {manager_email}\n\n"
        f"Thank you."
    )

    send_mail(
        subject,
        message,
        settings.DEFAULT_FROM_EMAIL,
        [client_email],
        fail_silently=True
    )

#22. Send Project Assignment Email Notification to Manager
def send_manager_project_email(project):

    manager = project.assigned_manager

    if not manager or not manager.email:
        return

    client = project.client or project.user_client

    if client:
        client_name = (
            f"{client.first_name or ''} {client.last_name or ''}"
        ).strip()

        client_email = (
            getattr(client, 'email_id', None)
            or getattr(client, 'email', None)
            or "Not available"
        )
    else:
        client_name = "Not assigned"
        client_email = "Not available"

    subject = "New Project Assigned to You"

    message = (
        f"Hello {manager.first_name or manager.username},\n\n"
        f"A new project has been assigned to you.\n\n"
        f"Project Title: {project.project_title}\n"
        f"Project Status: {project.project_status_master.name if project.project_status_master else 'Not provided'}\n"
        f"Description: {project.description or 'Not provided'}\n\n"
        f"Client Name: {client_name}\n"
        f"Client Email: {client_email}\n\n"
        f"Thank you."
    )

    send_mail(
        subject,
        message,
        settings.DEFAULT_FROM_EMAIL,
        [manager.email],
        fail_silently=True
    )

#23. Project List Query Parameter Validation
class ProjectListQuerySerializer(serializers.Serializer):

    status = serializers.CharField(
        required=False,
        default='Active',
        error_messages={
            'invalid': 'Status must be a valid string.',
            'blank': 'Status cannot be blank.',
            'null': 'Status cannot be null.'
        }
    )

    client_id = serializers.CharField(
        required=False,
        allow_blank=True,
        error_messages={
            'invalid': 'client_id must be a valid string.',
            'null': 'client_id cannot be null.'
        }
    )

    manager_id = serializers.CharField(
        required=False,
        allow_blank=True,
        error_messages={
            'invalid': 'manager_id must be a valid string.',
            'null': 'manager_id cannot be null.'
        }
    )

    date_from = serializers.CharField(
        required=False,
        allow_blank=True,
        error_messages={
            'invalid': 'date_from must be a valid string.',
            'null': 'date_from cannot be null.'
        }
    )

    date_to = serializers.CharField(
        required=False,
        allow_blank=True,
        error_messages={
            'invalid': 'date_to must be a valid string.',
            'null': 'date_to cannot be null.'
        }
    )

    created_from = serializers.CharField(
        required=False,
        allow_blank=True,
        error_messages={
            'invalid': 'created_from must be a valid string.',
            'null': 'created_from cannot be null.'
        }
    )

    created_to = serializers.CharField(
        required=False,
        allow_blank=True,
        error_messages={
            'invalid': 'created_to must be a valid string.',
            'null': 'created_to cannot be null.'
        }
    )

    def validate_status(self, value):
        value = value.strip()

        if value.lower() not in ['active', 'inactive']:
            raise serializers.ValidationError(
                'Status must be active or inactive.'
            )

        return value

    def validate_client_id(self, value):
        if value:
            if not value.isdigit() or int(value) <= 0:
                raise serializers.ValidationError(
                    'Invalid client_id.'
                )

            if not Client.objects.filter(id=int(value)).exists():
                raise serializers.ValidationError(
                    'Client does not exist.'
                )

        return value

    def validate_manager_id(self, value):
        if value:
            if not value.isdigit() or int(value) <= 0:
                raise serializers.ValidationError(
                    'Invalid manager_id.'
                )

            if not User.objects.filter(id=int(value)).exists():
                raise serializers.ValidationError(
                    'Manager does not exist.'
                )

        return value

    def validate_date_from(self, value):
        if value and parse_date(value) is None:
            raise serializers.ValidationError(
                'Invalid date_from. Use YYYY-MM-DD.'
            )

        return value

    def validate_date_to(self, value):
        if value and parse_date(value) is None:
            raise serializers.ValidationError(
                'Invalid date_to. Use YYYY-MM-DD.'
            )

        return value

    def validate_created_from(self, value):
        if value and parse_date(value) is None:
            raise serializers.ValidationError(
                'Invalid created_from. Use YYYY-MM-DD.'
            )

        return value

    def validate_created_to(self, value):
        if value and parse_date(value) is None:
            raise serializers.ValidationError(
                'Invalid created_to. Use YYYY-MM-DD.'
            )

        return value

#24. Project Task List Query Parameter Validation
class ProjectTaskListQuerySerializer(serializers.Serializer):

    project_id = serializers.CharField(
        required=False,
        allow_blank=True,
        error_messages={
            'invalid': 'project_id must be a valid string.',
            'null': 'project_id cannot be null.'
        }
    )

    developer_id = serializers.CharField(
        required=False,
        allow_blank=True,
        error_messages={
            'invalid': 'developer_id must be a valid string.',
            'null': 'developer_id cannot be null.'
        }
    )

    def validate_project_id(self, value):
        if value and (not value.isdigit() or int(value) <= 0):
            raise serializers.ValidationError('Invalid project_id.')
        return value

    def validate_developer_id(self, value):
        if value and (not value.isdigit() or int(value) <= 0):
            raise serializers.ValidationError('Invalid developer_id.')
        return value

#25. Project Serializer
class ProjectTypeRelatedField(serializers.RelatedField):

    default_error_messages = {
        'invalid': 'Project type must be a valid ID or name.',
        'does_not_exist': 'Invalid project type. Please select a valid project type.'
    }

    def to_internal_value(self, data):

        if isinstance(data, bool):
            self.fail('invalid')

        queryset = self.get_queryset()

        if isinstance(data, int):
            project_type = queryset.filter(id=data).first()

        elif isinstance(data, str):
            value = data.strip()

            if not value:
                self.fail('invalid')

            if value.isdigit():
                project_type = queryset.filter(
                    id=int(value)
                ).first()
            else:
                project_type = queryset.filter(
                    name__iexact=value
                ).first()

        else:
            self.fail('invalid')

        if not project_type:
            self.fail('does_not_exist')

        return project_type

    def to_representation(self, value):
        return value.name

# 26. ProjectSerializer
class ProjectSerializer(serializers.ModelSerializer):

    client_id = ClientDetailsField(
        source='client',
        queryset=Client.objects.all(),
        required=False,
        allow_null=True,
        error_messages={
            'does_not_exist': 'Client does not exist.',
            'incorrect_type': 'Client ID must be a valid integer.',
            'null': 'Client ID cannot be null.'
        }
    )

    user_client_id = UserClientDetailsField(
        source='user_client',
        queryset=User.objects.filter(profile__name='Client'),
        required=False,
        allow_null=True,
        error_messages={
            'does_not_exist': 'User Client does not exist.',
            'incorrect_type': 'User Client ID must be a valid integer.',
            'null': 'User Client ID cannot be null.'
        }
    )

    assigned_manager = FlexibleManagerField(
        required=False,
        allow_null=True
    )

    assigned_by = serializers.SerializerMethodField()

    created_by = ProjectUserSerializer(read_only=True)

    updated_by = ProjectUserSerializer(
        source='modified_by',
        read_only=True
    )

    title = serializers.CharField(
        source='project_title',
        required=False,
        allow_null=False,
        error_messages={
            'required': 'Please provide a project title.',
            'invalid': 'Project title must be a valid string.',
            'blank': 'Project title cannot be blank.',
            'null': 'Project title cannot be null.'
        }
    )

    type = ProjectTypeRelatedField(
        source='project_type_master',
        queryset=ProjectType.objects.filter(is_active=True),
        required=False,
        allow_null=True
    )

    status = serializers.CharField(
        required=False,
        allow_null=True,
        error_messages={
            'invalid': 'Project status must be a valid ID or name.',
            'blank': 'Project status cannot be blank.',
            'null': 'Project status cannot be null.'
        }
    )

    attachments = ProjectAttachmentSerializer(
        many=True,
        read_only=True
    )

    new_attachments = serializers.ListField(
        child=serializers.FileField(
            error_messages={
                'required': 'Attachment file is required.',
                'invalid': 'Please provide a valid attachment file.',
                'null': 'Attachment file cannot be null.'
            }
        ),
        write_only=True,
        required=False,
        error_messages={
            'not_a_list': 'Attachments must be provided as a list.',
            'null': 'Attachments cannot be null.'
        }
    )

    delete_attachment_ids = serializers.JSONField(
        required=False,
        write_only=True,
        error_messages={
            'invalid': 'Attachment IDs cannot be null.',
            'null': 'Attachment IDs cannot be null.'
        }
    )

    class Meta:
        model = Project
        fields = [
            'id', 'client_id', 'user_client_id', 'assigned_manager',
            'assigned_by',
            'created_by', 'updated_by',
            'title', 'type', 'date_of_completion',
            'status', 'created_at', 'updated_at',
            'is_deleted', 'attachments', 'new_attachments',
            'delete_attachment_ids', 'description',
        ]

        read_only_fields = [
            'id', 'created_by', 'updated_by',
            'created_at', 'updated_at',
            'is_deleted', 'assigned_by'
        ]

    # Common dynamic permission helper
    def has_project_permission(self, codename):

        request = self.context.get('request')

        if not request or not request.user.is_authenticated:
            return False

        user = request.user
        profile = getattr(user, 'profile', None)

        # Super Admin has full access
        if profile and profile.name.strip().lower() == 'super admin':
            return True

        if not profile:
            return False

        return profile.permissions.filter(
            codename=codename,
            content_type__app_label='users'
        ).exists()

    def is_super_admin(self):

        request = self.context.get('request')

        if not request or not request.user.is_authenticated:
            return False

        profile = getattr(request.user, 'profile', None)

        return bool(
            profile and profile.name.strip().lower() == 'super admin'
        )

    def get_assigned_by(self, instance):

        request = self.context.get('request')

        if not request or not request.user.is_authenticated:
            return None

        user = request.user
        profile = getattr(user, 'profile', None)

        if not profile or profile.name != 'Team Leader':
            return None

        mapping = ProjectMapping.objects.filter(
            project=instance,
            assign_to=user
        ).select_related(
            'created_by',
            'created_by__profile'
        ).first()

        if not mapping or not mapping.created_by:
            return None

        assigned_user = mapping.created_by
        assigned_profile = getattr(assigned_user, 'profile', None)

        return {
            'id': assigned_user.id,
            'username': assigned_user.username,
            'first_name': assigned_user.first_name,
            'last_name': assigned_user.last_name,
            'email': assigned_user.email,
            'profiles': {
                'id': assigned_profile.id,
                'role': assigned_profile.name.lower(),
                'is_default': assigned_profile.is_default
            } if assigned_profile else None
        }

    def to_representation(self, instance):

        data = super().to_representation(instance)

        # Project Type ID and Name
        data['type'] = (
            {
                'id': instance.project_type_master.id,
                'name': instance.project_type_master.name
            }
            if instance.project_type_master
            else None
        )

        # Project Status ID and Name
        data['status'] = (
            {
                'id': instance.project_status_master.id,
                'name': instance.project_status_master.name
            }
            if instance.project_status_master
            else None
        )

        request = self.context.get('request')

        if (
            not request
            or not request.user.is_authenticated
            or not getattr(request.user, 'profile', None)
            or request.user.profile.name != 'Team Leader'
        ):
            data.pop('assigned_by', None)

        if instance.client_id:
            data.pop('user_client_id', None)

        elif instance.user_client_id:
            data.pop('client_id', None)

        if instance.modified_by_id is None:
            data.pop('updated_by', None)
            data.pop('updated_at', None)

        if request and request.method in ['POST', 'PUT', 'PATCH']:

            payload_fields = [
                'client_id',
                'user_client_id',
                'type',
                'status',
                'date_of_completion',
                'description'
            ]

            for field in payload_fields:
                if field not in request.data:
                    data.pop(field, None)

        return data

    def validate_status(self, value):

        if value is None:
            return None

        value = value.strip()

        if not value:
            raise serializers.ValidationError(
                'Project status cannot be blank.'
            )

        if value.isdigit():

            project_status = ProjectStatus.objects.filter(
                id=int(value),
                is_active=True
            ).first()

            if not project_status:
                raise serializers.ValidationError(
                    'Invalid project status ID. Please select a valid status.'
                )

            return project_status

        project_status = ProjectStatus.objects.filter(
            name__iexact=value,
            is_active=True
        ).first()

        if not project_status:
            raise serializers.ValidationError(
                'Invalid project status. Please select a valid status.'
            )

        return project_status

    def validate(self, attrs):

        if 'status' in attrs:
            attrs['project_status_master'] = attrs.pop('status')

        # Dynamic permission check for changing project type
        if (
            'project_type_master' in attrs
            and self.instance is not None
        ):

            if not self.has_project_permission('change_project'):
                raise serializers.ValidationError({
                    'type': 'You do not have permission to change the project type.'
                })

        if self.instance is None:

            errors = {}

            if 'project_title' not in attrs:
                errors['title'] = 'Please provide a project title.'

            manager = attrs.get(
                'assigned_manager',
                serializers.empty
            )

            if manager is serializers.empty or manager is None:
                errors['assigned_manager'] = (
                    'Please assign a Manager to this project.'
                )

            if errors:
                raise serializers.ValidationError(errors)

        client = attrs.get('client', serializers.empty)
        user_client = attrs.get('user_client', serializers.empty)

        if (
            client is not serializers.empty and client is not None
            and user_client is not serializers.empty and user_client is not None
        ):
            raise serializers.ValidationError({
                'client_id': 'Assign either old Client or User Client, not both.'
            })

        if client is not serializers.empty and client is not None:
            attrs['user_client'] = None

        elif user_client is not serializers.empty and user_client is not None:
            attrs['client'] = None

        return attrs

    def validate_title(self, value):

        value = value.strip()

        if not value:
            raise serializers.ValidationError(
                'Project title cannot be empty.'
            )

        queryset = Project.objects.filter(
            project_title__iexact=value,
            is_deleted=False
        )

        if self.instance:
            queryset = queryset.exclude(
                pk=self.instance.pk
            )

        if queryset.exists():
            raise serializers.ValidationError(
                'Project with this title already exists.'
            )

        return value

    
    
    # Dynamic permission for adding attachments
    
    def validate_new_attachments(self, files):

        if not files:
            return files

        # All users need add_project permission
        if not self.has_project_permission('add_project'):
            raise serializers.ValidationError(
                'You do not have permission to add project attachments.'
            )

        # Non-creators can upload only if:
        # 1. Project was created by Super Admin/Admin, OR
        # 2. User is the assigned Manager.
        if self.instance is not None and not self.is_super_admin():

            user = self.context['request'].user

            if self.instance.created_by_id != user.id:

                creator_profile = getattr(
                    self.instance.created_by,
                    'profile',
                    None
                )

                creator_role = (
                    creator_profile.name.strip().lower()
                    if creator_profile else ''
                )

                is_admin_created = creator_role in [
                    'super admin',
                    'admin'
                ]

                is_assigned_manager = (
                    getattr(self.instance, 'assigned_manager_id', None)
                    == user.id
                    and getattr(
                        getattr(user, 'profile', None),
                        'name',
                        ''
                    ).strip().lower() == 'manager'
                )

                if not is_admin_created and not is_assigned_manager:
                    raise serializers.ValidationError(
                        'You can only add attachments to projects created by you, Super Admin, Admin or assigned to you as Manager.'
                    )

        allowed_extensions = [
            '.pdf', '.txt', '.xls', '.xlsx',
            '.doc', '.docx', '.jpg', '.jpeg',
            '.png', '.gif'
        ]

        max_size = 10 * 1024 * 1024

        for file in files:

            if file.size > max_size:
                raise serializers.ValidationError(
                    f'{file.name}: File size cannot exceed 10 MB.'
                )

            extension = '.' + file.name.split('.')[-1].lower()

            if extension not in allowed_extensions:
                raise serializers.ValidationError(
                    f'{file.name}: This file type is not allowed.'
                )

        return files


    # Dynamic permission for deleting attachments
    
    def validate_delete_attachment_ids(self, ids):

        if self.instance is None:
            raise serializers.ValidationError(
                'Attachments cannot be deleted while creating a project.'
            )

        if not isinstance(ids, list):
            raise serializers.ValidationError(
                'Attachment IDs must be a list.'
            )

        if not all(type(i) is int and i > 0 for i in ids):
            raise serializers.ValidationError(
                'All attachment IDs must be positive integers.'
            )

        if not ids:
            return ids

        attachments = self.instance.attachments.filter(id__in=ids)

        existing_ids = set(
            attachments.values_list('id', flat=True)
        )

        invalid_ids = set(ids) - existing_ids

        if invalid_ids:
            raise serializers.ValidationError(
                f'Invalid attachment IDs: {list(invalid_ids)}'
            )

        request = self.context.get('request')

        if not request or not request.user.is_authenticated:
            raise serializers.ValidationError(
                'You do not have permission to delete attachments.'
            )

        user = request.user

        # Super Admin can delete any attachment
        if self.is_super_admin():
            return ids

        # Other users need delete_project permission
        if not self.has_project_permission('delete_project'):
            raise serializers.ValidationError(
                'You do not have permission to delete attachments.'
            )

        profile = getattr(user, 'profile', None)

        user_role = (
            profile.name.strip().lower()
            if profile else ''
        )

        # Super Admin uploaded attachments are protected
        if attachments.filter(
            uploaded_by__profile__name__iexact='Super Admin'
        ).exists():
            raise serializers.ValidationError(
                'You cannot delete attachments uploaded by Super Admin.'
            )

        # Admin can delete non-Super-Admin attachments
        if user_role == 'admin':
            return ids

        # Admin uploaded attachments are protected from other roles
        if attachments.filter(
            uploaded_by__profile__name__iexact='Admin'
        ).exists():
            raise serializers.ValidationError(
                'You cannot delete attachments uploaded by Admin.'
            )

        # Manager, Team Leader and Developer can delete only
        # attachments uploaded by themselves.
        unauthorized_attachments = attachments.exclude(
            uploaded_by=user
        )

        if unauthorized_attachments.exists():
            raise serializers.ValidationError(
                'You can only delete attachments uploaded by you.'
            )

        return ids

    def create(self, validated_data):

        files = validated_data.pop('new_attachments', [])
        validated_data.pop('delete_attachment_ids', [])

        project = Project.objects.create(**validated_data)

        request = self.context.get('request')

        uploaded_by = (
            request.user
            if request and request.user.is_authenticated
            else None
        )

        for file in files:
            ProjectAttachment.objects.create(
                project=project,
                attachment=file,
                uploaded_by=uploaded_by
            )

        send_client_project_email(project)
        send_manager_project_email(project)

        return project

    def update(self, instance, validated_data):

        files = validated_data.pop('new_attachments', [])

        delete_ids = validated_data.pop(
            'delete_attachment_ids', []
        )

        instance = super().update(instance, validated_data)

        request = self.context.get('request')

        uploaded_by = (
            request.user
            if request and request.user.is_authenticated
            else None
        )

        # Add new attachments
        for file in files:
            ProjectAttachment.objects.create(
                project=instance,
                attachment=file,
                uploaded_by=uploaded_by
            )

        # Permanently delete attachments from database and disk
        for attachment in instance.attachments.filter(
            id__in=delete_ids
        ):
            if attachment.attachment:
                attachment.attachment.delete(save=False)

            attachment.delete()

        return instance

#27 Project Mapping Serializer
class ProjectMappingSerializer(serializers.ModelSerializer):

    project = serializers.PrimaryKeyRelatedField(
        queryset=Project.objects.filter(is_deleted=False),
        required=True,
        error_messages={
            'required': 'Please provide a project ID.',
            'does_not_exist': 'Project does not exist.',
            'incorrect_type': 'Project ID must be a valid integer.',
            'null': 'Project ID cannot be null.'
        }
    )

    assign_to = serializers.PrimaryKeyRelatedField(
        many=True,
        queryset=User.objects.filter(
            profile__name__iexact='Team Leader',
            status='Active'
        ),
        required=False,
        error_messages={
            'does_not_exist': 'Team Leader does not exist or is inactive.',
            'incorrect_type': 'Team Leader ID must be a valid integer.',
            'null': 'Team Leader IDs cannot be null.'
        }
    )

    developers = serializers.PrimaryKeyRelatedField(
        many=True,
        queryset=User.objects.filter(
            profile__name__iexact='Developer',
            status='Active'
        ),
        required=False,
        error_messages={
            'does_not_exist': 'Developer does not exist or is inactive.',
            'incorrect_type': 'Developer ID must be a valid integer.',
            'null': 'Developer IDs cannot be null.'
        }
    )

    class Meta:
        model = ProjectMapping
        fields = ['id', 'project', 'assign_to', 'developers']

    def validate_assign_to(self, team_leaders):

        leader_ids = [leader.id for leader in team_leaders]

        if len(leader_ids) != len(set(leader_ids)):
            raise serializers.ValidationError(
                'Duplicate Team Leader IDs are not allowed.'
            )

        action = self.context.get('mapping_action')

        if self.instance and action == 'assign_team_leaders':

            existing_ids = set(
                self.instance.assign_to.values_list('id', flat=True)
            )

            duplicate_ids = [
                leader.id
                for leader in team_leaders
                if leader.id in existing_ids
            ]

            if duplicate_ids:
                raise serializers.ValidationError(
                    f'Team Leader {duplicate_ids} is already assigned to this project.'
                )

        if self.instance and action == 'remove_team_leaders':

            existing_ids = set(
                self.instance.assign_to.values_list('id', flat=True)
            )

            not_assigned_ids = [
                leader.id
                for leader in team_leaders
                if leader.id not in existing_ids
            ]

            if not_assigned_ids:
                raise serializers.ValidationError(
                    f'Team Leader {not_assigned_ids} is not assigned to this project.'
                )

        return team_leaders

    def validate_developers(self, developers):

        developer_ids = [developer.id for developer in developers]

        if len(developer_ids) != len(set(developer_ids)):
            raise serializers.ValidationError(
                'Duplicate Developer IDs are not allowed.'
            )

        action = self.context.get('mapping_action')

        if self.instance and action == 'remove_developers':

            existing_ids = set(
                self.instance.developers.values_list('id', flat=True)
            )

            not_assigned_ids = [
                developer.id
                for developer in developers
                if developer.id not in existing_ids
            ]

            if not_assigned_ids:
                raise serializers.ValidationError(
                    f'Developer(s) with ID {not_assigned_ids} are not assigned to this project.'
                )

        elif self.instance and action == 'assign_developers':

            assignments = self.instance.developer_assignments or {}

            assigned_developer_ids = set()

            for assigned_ids in assignments.values():
                assigned_developer_ids.update(
                    int(developer_id)
                    for developer_id in assigned_ids
                )

            duplicate_ids = [
                developer.id
                for developer in developers
                if developer.id in assigned_developer_ids
            ]

            if duplicate_ids:
                raise serializers.ValidationError(
                    f'Developer(s) with ID {duplicate_ids} are already assigned to a Team Leader.'
                )

            existing_ids = set(
                self.instance.developers.values_list('id', flat=True)
            )

            untracked_ids = [
                developer.id
                for developer in developers
                if developer.id in existing_ids
            ]

            if untracked_ids:
                raise serializers.ValidationError(
                    f'Developer(s) with ID {untracked_ids} have existing assignments without Team Leader ownership. Please remove and assign them again.'
                )

        elif self.instance:

            existing_ids = set(
                self.instance.developers.values_list('id', flat=True)
            )

            other_mapping_ids = set(
                ProjectMapping.objects.filter(
                    project=self.instance.project,
                    developers__in=developers
                ).exclude(
                    id=self.instance.id
                ).values_list(
                    'developers__id',
                    flat=True
                ).distinct()
            )

            duplicate_ids = [
                developer.id
                for developer in developers
                if developer.id in existing_ids
                or developer.id in other_mapping_ids
            ]

            if duplicate_ids:
                raise serializers.ValidationError(
                    f'Developer(s) with ID {duplicate_ids} are already assigned to this project.'
                )

        return developers

    def validate(self, attrs):

        request = self.context.get('request')
        action = self.context.get('mapping_action')

        if self.instance and 'project' in attrs:
            raise serializers.ValidationError({
                'project': 'You cannot change the project of an existing mapping.'
            })

        if action == 'remove_team_leaders':

            if not attrs.get('assign_to'):
                raise serializers.ValidationError({
                    'assign_to': 'Please provide Team Leader ID(s) to remove.'
                })

        if action == 'remove_developers':

            if not attrs.get('developers'):
                raise serializers.ValidationError({
                    'developers': 'Please provide Developer ID(s) to remove.'
                })

        if request and request.user.is_authenticated:

            user = request.user
            profile = getattr(user, 'profile', None)
            role = profile.name if profile else ''

            project = attrs.get(
                'project',
                self.instance.project if self.instance else None
            )

            if role == 'Manager':

                if 'assign_to' not in self.initial_data:
                    raise serializers.ValidationError({
                        'assign_to': 'This field is required.'
                    })

                if project is None:
                    raise serializers.ValidationError({
                        'project': 'Project is required.'
                    })

                if project.assigned_manager_id != user.id:
                    raise serializers.ValidationError({
                        'project': 'You can only assign users to projects assigned to you.'
                    })

                if not self.instance and not attrs.get('assign_to'):
                    raise serializers.ValidationError({
                        'assign_to': 'Please assign at least one Team Leader.'
                    })

            elif role == 'Team Leader':

                if not self.instance:
                    raise serializers.ValidationError({
                        'project': 'Team Leaders can assign Developers only to their existing project mappings.'
                    })

                if not ProjectMapping.objects.filter(
                    id=self.instance.id,
                    assign_to=user
                ).exists():
                    raise serializers.ValidationError({
                        'project': 'You can assign Developers only to your mapped projects.'
                    })

                if 'assign_to' in attrs:
                    raise serializers.ValidationError({
                        'assign_to': 'Team Leaders cannot assign other Team Leaders.'
                    })

                if not attrs.get('developers'):
                    raise serializers.ValidationError({
                        'developers': 'Please assign at least one Developer.'
                    })

        return attrs

    def to_representation(self, instance):

        data = super().to_representation(instance)

        project = instance.project

        data['project'] = ProjectSerializer(
            project,
            context=self.context
        ).data if project else None

        request = self.context.get('request')

        team_leaders = instance.assign_to.all()

        if request and request.user.is_authenticated:

            user = request.user
            profile = getattr(user, 'profile', None)
            role = profile.name if profile else ''

            if role == 'Team Leader':
                team_leaders = team_leaders.filter(id=user.id)

        if team_leaders.exists():

            data['assign_to'] = [
                {
                    'id': team_leader.id,
                    'username': team_leader.username,
                    'first_name': team_leader.first_name,
                    'last_name': team_leader.last_name,
                    'email': team_leader.email,
                    'profiles': {
                        'id': team_leader.profile.id,
                        'role': team_leader.profile.name.lower(),
                        'is_default': team_leader.profile.is_default
                    } if team_leader.profile else None
                }
                for team_leader in team_leaders
            ]

        else:
            data.pop('assign_to', None)

        developers = instance.developers.all()

        if developers.exists():

            data['developers'] = [
                {
                    'id': developer.id,
                    'username': developer.username,
                    'first_name': developer.first_name,
                    'last_name': developer.last_name,
                    'email': developer.email,
                    'profiles': {
                        'id': developer.profile.id,
                        'role': developer.profile.name.lower(),
                        'is_default': developer.profile.is_default
                    } if developer.profile else None
                }
                for developer in developers
            ]

        else:
            data.pop('developers', None)

        if request and request.user.is_authenticated:

            profile = getattr(request.user, 'profile', None)
            role = profile.name if profile else ''

            if role == 'Team Leader':

                project_data = data.get('project', {})
                project_data.pop('assigned_by', None)

                data['project'] = project_data

            elif role == 'Developer':

                data.pop('id', None)
                data.pop('assign_to', None)

        # Put mapping_id at the top of the response.
        if self.context.get('hide_mapping_id'):
            data.pop('id', None)
        else:
            mapping_id = data.pop('id', instance.id)
            data = {
                'mapping_id': mapping_id,
                **data
            }

        return data

#28. Manager Details Serializer
class ManagerSerializer(serializers.ModelSerializer):
    role = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = [
            'id',
            'username',
            'first_name',
            'last_name',
            'email',
            'role'
        ]

    def get_role(self, obj):
        if obj.profile:
            return {
                'id': obj.profile.id,
                'role': obj.profile.name,
                'is_default': obj.profile.is_default
            }

        return None

#.29 Task User Related Field
class TaskUserRelatedField(serializers.PrimaryKeyRelatedField):

    def use_pk_only_optimization(self):
        return False

    def to_representation(self, value):

        if hasattr(value, 'all'):
            return [
                ManagerSerializer(user).data
                for user in value.all()
            ]

        return ManagerSerializer(value).data

#30. User Profile Details Serializer
class ProfileSerializer(serializers.ModelSerializer):
    role = serializers.CharField(source='name', read_only=True)

    class Meta:
        model = Profile
        fields = ['id', 'role', 'is_default']

#31. Profile Create, Update and Validation Serializer
class ProfileCRUDSerializer(serializers.ModelSerializer):

    role = serializers.CharField(
        source='name',
        required=True,
        allow_blank=False,
        max_length=100,
        error_messages={
            'required': 'Please provide a role.',
            'invalid': 'Role must be a valid string.',
            'blank': 'Role cannot be blank.',
            'null': 'Role cannot be null.',
            'max_length': 'Role cannot contain more than 100 characters.'
        }
    )

    permissions = serializers.PrimaryKeyRelatedField(
        queryset=Permission.objects.filter(
            content_type__app_label='users'
        ).exclude(
            content_type__model__in=[
                'useraddress',
                'usercommunication'
            ]
        ),
        many=True,
        required=False
    )

    class Meta:
        model = Profile
        fields = [
            'id',
            'role',
            'is_default',
            'permissions'
        ]
        read_only_fields = ['id', 'is_default']

    def to_representation(self, instance):
        data = super().to_representation(instance)

        request = self.context.get('request')

        if request and request.method in ['PUT', 'PATCH']:
            if 'permissions' not in request.data:
                data.pop('permissions', None)
        else:
            data.pop('permissions', None)

        return data

    def to_internal_value(self, data):

        if not isinstance(data, dict):
            raise serializers.ValidationError({
                'detail': 'Request data must be a JSON object.'
            })

        if 'role' in data and not isinstance(data['role'], str):
            raise serializers.ValidationError({
                'role': 'Role must be a string.'
            })

        return super().to_internal_value(data)

    def validate_role(self, value):

        value = value.strip()

        if not value:
            raise serializers.ValidationError(
                "Role cannot be empty."
            )

        if not value.replace(' ', '').isalpha():
            raise serializers.ValidationError(
                "Role must contain only alphabetic characters."
            )

        # Prevent updating with the same role name
        if self.instance and value.lower() == self.instance.name.lower():
            raise serializers.ValidationError(
                "Profile is already updated."
            )

        # Do not allow role/name changes when profile is assigned to users
        if self.instance and self.instance.users.exists():
            raise serializers.ValidationError(
                "This profile is currently in use. Its role/name cannot be changed, but permissions can be updated."
            )

        # Check duplicate role names
        queryset = Profile.objects.filter(name__iexact=value)

        if self.instance:
            queryset = queryset.exclude(pk=self.instance.pk)

        if queryset.exists():
            raise serializers.ValidationError(
                "This role already exists."
            )

        return value

    def validate_permissions(self, value):

        permission_ids = [permission.id for permission in value]

        if len(permission_ids) != len(set(permission_ids)):
            raise serializers.ValidationError(
                "Duplicate permissions are not allowed."
            )

        return value

    
    # Create Custom Profile
    def create(self, validated_data):

        permissions = validated_data.pop('permissions', [])

        role = validated_data['name']
        created_by = validated_data.get('created_by')

        creator_profile = getattr(created_by, 'profile', None)

        # Only Super Admin and Admin-created profiles are default
        is_default = (
            creator_profile is not None
            and creator_profile.name in ['Super Admin', 'Admin']
        )

        profile = Profile.objects.create(
            name=role,
            profile_data={"role": role},
            is_default=is_default,
            created_by=created_by
        )

        profile.permissions.set(permissions)

        return profile

    # Update Custom Profile
    @transaction.atomic
    def update(self, instance, validated_data):

        permissions = validated_data.pop('permissions', None)

        role = validated_data.get('name', instance.name)

        # Update role only when supplied
        if 'name' in validated_data:
            instance.name = role
            instance.profile_data = {
                **(instance.profile_data or {}),
                "role": role
            }

        if 'modified_by' in validated_data:
            instance.modified_by = validated_data['modified_by']

        instance.save()

        if permissions is not None:

            # Get existing Profile permission IDs
            old_permission_ids = set(
                instance.permissions.values_list('id', flat=True)
            )

            # Get new Profile permission IDs
            new_permission_ids = {
                permission.id for permission in permissions
            }

            # Find removed Profile permissions
            removed_permission_ids = (
                old_permission_ids - new_permission_ids
            )

            # Update Profile permissions
            instance.permissions.set(permissions)

            # Get all users belonging to this Profile
            users = User.objects.filter(
                profile=instance
            ).select_for_update()

            removed_permissions = list(
                Permission.objects.filter(
                    id__in=removed_permission_ids
                )
            )

            # Synchronize associated users
            for user in users:

                if not permissions:
                    user.user_permissions.clear()
                    continue

                user.user_permissions.add(*permissions)

                if removed_permissions:
                    user.user_permissions.remove(*removed_permissions)

        return instance

#32.Profile Role Query Parameter Validation
class ProfileRoleQuerySerializer(serializers.Serializer):

    role = serializers.CharField(
        required=False,
        allow_blank=True,
        error_messages={
            'invalid': 'Role must be a valid string.',
            'null': 'Role cannot be null.'
        }
    )

    def validate(self, data):
        role = data.get('role', '')

        if role:
            try:
                data['profile'] = Profile.objects.get(
                    name__iexact=role
                )
            except Profile.DoesNotExist:
                raise serializers.ValidationError(
                    'Profile does not exist.'
                )

        return data

#33. Profile Detail Action Validation
class ProfileDetailActionSerializer(serializers.Serializer):

    pk = serializers.CharField(
        required=True,
        error_messages={
            'required': 'Please provide a profile ID.',
            'invalid': 'Profile ID must be a valid string.',
            'blank': 'Profile ID cannot be blank.',
            'null': 'Profile ID cannot be null.'
        }
    )

    def validate(self, attrs):

        pk = attrs['pk']

        if not pk.isdigit() or int(pk) <= 0:
            raise serializers.ValidationError({
                'profile_not_found':
                    'Invalid profile ID or profile not found.'
            })

        try:
            profile = Profile.objects.get(pk=int(pk))
        except Profile.DoesNotExist:
            raise serializers.ValidationError({
                'profile_not_found':
                    'Invalid profile ID or profile not found.'
            })

        action = self.context.get('action')
        request_data = self.context.get('request_data', {})

        # Check whether profile is assigned to any user
        is_in_use = profile.users.exists()

        # In-use profile cannot be deleted
        if action == 'delete' and is_in_use:
            raise serializers.ValidationError({
                'profile_in_use':
                    'This profile is currently in use and cannot be deleted.'
            })

        # In-use profile name cannot be changed.
        # Permission updates are still allowed.
        if action in ['put', 'patch'] and is_in_use:

            if 'role' in request_data:
                raise serializers.ValidationError({
                    'profile_in_use':
                        'This profile is currently in use. Its role/name cannot be changed, but permissions can be updated.'
                })

        attrs['profile'] = profile

        return attrs

#34.Profile Users Query Parameter Validation
class ProfileUsersQuerySerializer(serializers.Serializer):

    role = serializers.CharField(
        required=True,
        allow_blank=False,
        error_messages={
            'required': 'Please provide role parameter.',
            'blank': 'Please provide role parameter.',
            'invalid': 'Role must be a valid string.',
            'null': 'Role cannot be null.'
        }
    )

    def validate_role(self, value):

        try:
            return Profile.objects.get(name__iexact=value.strip())

        except Profile.DoesNotExist:
            raise serializers.ValidationError(
                'Profile does not exist.'
            )

#35. Project Task Serializer
class ProjectTaskStatusField(serializers.Field):

    default_error_messages = {
        'invalid': 'Task status must be a valid ID or name.',
        'null': 'Task status cannot be null.'
    }

    def to_internal_value(self, data):

        if isinstance(data, bool):
            self.fail('invalid')

        if isinstance(data, int):
            status = TaskStatus.objects.filter(
                id=data,
                is_active=True
            ).first()

        elif isinstance(data, str):

            value = data.strip()

            if not value:
                raise serializers.ValidationError(
                    'Task status cannot be blank.'
                )

            if value.isdigit():
                status = TaskStatus.objects.filter(
                    id=int(value),
                    is_active=True
                ).first()
            else:
                status = TaskStatus.objects.filter(
                    name__iexact=value,
                    is_active=True
                ).first()

        else:
            self.fail('invalid')

        if not status:
            raise serializers.ValidationError(
                'Please provide a valid task status ID or name.'
            )

        return status

    def to_representation(self, value):

        if value:
            return value.name

        return None

#36 ProjectTaskSerializer
class ProjectTaskSerializer(serializers.ModelSerializer):

    action = serializers.CharField(
        required=False,
        write_only=True,
        error_messages={
            'invalid': 'Action must be a valid string.',
            'blank': 'Action cannot be blank.',
            'null': 'Action cannot be null.'
        }
    )

    project_id = serializers.PrimaryKeyRelatedField(
        source='project',
        queryset=Project.objects.all(),
        write_only=True,
        required=True,
        allow_null=False,
        error_messages={
            'required': 'Please provide a project ID.',
            'does_not_exist': 'Project does not exist.',
            'incorrect_type': 'Project ID must be a valid integer.',
            'null': 'Project ID cannot be null.'
        }
    )

    project = serializers.SerializerMethodField()

    developers = TaskUserRelatedField(
        queryset=User.objects.all(),
        required=False,
        error_messages={
            'does_not_exist': 'Developer does not exist.',
            'incorrect_type': 'Developer ID must be a valid integer.'
        }
    )

    team_leader = TaskUserRelatedField(
        queryset=User.objects.all(),
        required=False,
        error_messages={
            'does_not_exist': 'Team Leader does not exist.',
            'incorrect_type': 'Team Leader ID must be a valid integer.'
        }
    )

    attachments = ProjectAttachmentSerializer(
        many=True,
        read_only=True
    )

    task_title = serializers.CharField(
        error_messages={
            'required': 'Please provide a task title.',
            'invalid': 'Task title must be a valid string.',
            'blank': 'Task title cannot be blank.',
            'null': 'Task title cannot be null.'
        }
    )

    description = serializers.CharField(
        required=False,
        allow_null=True,
        allow_blank=True,
        error_messages={
            'invalid': 'Description must be a valid string.',
            'null': 'Description cannot be null.'
        }
    )

    completion_date = serializers.DateField(
        required=False,
        allow_null=True,
        error_messages={
            'invalid': 'Invalid completion date. Use YYYY-MM-DD.',
        }
    )

    deadline_date = serializers.DateField(
        required=True,
        allow_null=False,
        error_messages={
            'required': 'Please provide deadline date.',
            'invalid': 'Invalid deadline date. Use YYYY-MM-DD.',
            'null': 'Deadline date cannot be null.'
        }
    )

    start_date = serializers.DateField(
        required=False,
        allow_null=True,
        error_messages={
            'invalid': 'Invalid start date. Use YYYY-MM-DD.',
        }
    )

    task_status = serializers.CharField(
        required=True,
        allow_null=False,
        error_messages={
            'required': 'Please provide task status.',
            'invalid': 'Task status must be a valid string or ID.',
            'blank': 'Task status cannot be blank.',
            'null': 'Task status cannot be null.'
        }
    )

    created_by = ProjectUserSerializer(read_only=True)
    modified_by = ProjectUserSerializer(read_only=True)

    class Meta:
        model = ProjectTask

        fields = [
            'id',
            'action',
            'task_title',
            'description',
            'project',
            'project_id',
            'developers',
            'team_leader',
            'attachments',
            'completion_date',
            'deadline_date',
            'task_status',
            'start_date',
            'created_by',
            'modified_by',
            'created_at',
            'updated_at'
        ]

        read_only_fields = [
            'id',
            'created_by',
            'modified_by',
            'created_at',
            'updated_at'
        ]
    def has_task_permission(self, user, codename):

        if not user or not user.is_authenticated:
            return False

        profile = getattr(user, 'profile', None)

        if not profile:
            return False

        return profile.permissions.filter(
            codename=codename,
            content_type__app_label='users'
        ).exists()

    def get_project(self, obj):

        if not obj.project:
            return None

        return {
            'id': obj.project.id,
            'project_title': obj.project.project_title,
            'description': obj.project.description,
            'start_date': obj.project.start_date,
            'date_of_completion': obj.project.date_of_completion
        }

    def create(self, validated_data):

        validated_data.pop('action', None)

        developer = validated_data.pop('developers', None)
        team_leader = validated_data.pop('team_leader', None)

        request = self.context.get('request')

        if request and request.user.is_authenticated:

            profile = getattr(request.user, 'profile', None)
            role = profile.name if profile else ''

            if role == 'Team Leader':
                team_leader = request.user

        task = super().create(validated_data)

        if developer is not None:
            task.developers.set([developer])

        if team_leader is not None:
            task.team_leader.set([team_leader])

        return task

    def update(self, instance, validated_data):

        validated_data.pop('action', None)

        developer = validated_data.pop(
            'developers',
            serializers.empty
        )

        team_leader = validated_data.pop(
            'team_leader',
            serializers.empty
        )

        instance = super().update(instance, validated_data)

        if developer is not serializers.empty:
            instance.developers.set(
                [developer] if developer else []
            )

        if team_leader is not serializers.empty:
            instance.team_leader.set(
                [team_leader] if team_leader else []
            )

        return instance

    def validate_task_status(self, value):

        value = str(value).strip()

        if not value:
            raise serializers.ValidationError(
                'Task status cannot be blank.'
            )

        if value.isdigit():

            task_status = TaskStatus.objects.filter(
                id=int(value)
            ).first()

        else:

            task_status = TaskStatus.objects.filter(
                name__iexact=value
            ).first()

        if not task_status:
            raise serializers.ValidationError(
                'Invalid task status. Please provide a valid status ID or name.'
            )

        return task_status.name

    def validate_developers(self, developer):

        if (
            not developer.profile
            or developer.profile.name.strip().lower() != 'developer'
        ):
            raise serializers.ValidationError(
                f"User {developer.id} must have Developer role."
            )

        if developer.status != 'Active':
            raise serializers.ValidationError(
                f"User {developer.id} is inactive."
            )

        return developer

    def validate_team_leader(self, leader):

        if (
            not leader.profile
            or leader.profile.name.strip().lower() != 'team leader'
        ):
            raise serializers.ValidationError(
                f"User {leader.id} must have Team Leader role."
            )

        if leader.status != 'Active':
            raise serializers.ValidationError(
                f"User {leader.id} is inactive."
            )

        return leader

    def validate(self, attrs):

        action = attrs.get('action')

        if action is not None:

            action = action.strip().lower()

            if action != 'delete':
                raise serializers.ValidationError({
                    'action': 'Invalid action. Only delete is allowed.'
                })

            attrs['action'] = action

            return attrs

        request = self.context.get('request')

        if request and request.user.is_authenticated:

            user = request.user
            profile = getattr(user, 'profile', None)
            role = profile.name.strip().lower() if profile else ''

            is_super_admin = role == 'super admin'

            # Dynamic permission check for CREATE
            if self.instance is None and not is_super_admin:

                if not self.has_task_permission(user, 'add_projecttask'):

                    raise serializers.ValidationError({
                        'error': 'You do not have permission to create tasks.'
                    })

            # Dynamic permission check for UPDATE
            if self.instance and not is_super_admin:

                if not self.has_task_permission(user, 'change_projecttask'):

                    raise serializers.ValidationError({
                        'error': 'You do not have permission to update tasks.'
                    })

            # Existing creator-based update workflow
            if self.instance:

                creator = self.instance.created_by

                creator_profile = (
                    getattr(creator, 'profile', None)
                    if creator else None
                )

                creator_role = (
                    creator_profile.name.strip().lower()
                    if creator_profile else ''
                )

                full_access = False
                allowed_fields = None

                # Super Admin: Full access
                if is_super_admin:

                    full_access = True

                # Admin: Existing creator restrictions
                elif role == 'admin':

                    if creator_role in [
                        'admin',
                        'manager',
                        'team leader'
                    ]:
                        full_access = True

                    else:
                        allowed_fields = {
                            'description',
                            'task_status'
                        }

                # Manager: Existing creator restrictions
                elif role == 'manager':

                    if creator_role in [
                        'manager',
                        'team leader'
                    ]:
                        full_access = True

                    else:
                        allowed_fields = {
                            'description',
                            'task_status'
                        }

                # Team Leader: Only own-created tasks get full access
                elif role == 'team leader':

                    if user.id == self.instance.created_by_id:

                        full_access = True

                    else:

                        raise serializers.ValidationError({
                            'error': 'You do not have permission.'
                        })

                # Developer:
                # Own-created task: Full access
                # Other task: Only task status
                elif role == 'developer':

                    if user.id == self.instance.created_by_id:

                        full_access = True

                    else:

                        allowed_fields = {
                            'task_status'
                        }

                else:

                    raise serializers.ValidationError({
                        'error': 'You do not have permission.'
                    })

                # Existing restricted-field validation
                if not full_access:

                    provided_fields = set(request.data.keys())

                    provided_fields.discard('action')

                    invalid_fields = (
                        provided_fields - allowed_fields
                    )

                    if invalid_fields:

                        raise serializers.ValidationError({
                            'error': 'You do not have permission.',
                            'invalid_fields': sorted(invalid_fields)
                        })

            project = attrs.get(
                'project',
                self.instance.project if self.instance else None
            )

            # Existing Admin project restriction
            if role == 'admin' and project and self.instance is None:

                if (
                    project.created_by
                    and project.created_by.profile
                    and project.created_by.profile.name.strip().lower() == 'super admin'
                ):

                    raise serializers.ValidationError({
                        'project_id': 'You cannot create tasks in projects created by Super Admin.'
                    })

            # Existing Manager assigned-project restriction
            if role == 'manager' and self.instance is None:

                if project and project.assigned_manager_id != user.id:

                    raise serializers.ValidationError({
                        'project_id': 'You can create tasks only in your assigned projects.'
                    })

            # Existing Team Leader ProjectMapping workflow
            if role == 'team leader':

                mapping = ProjectMapping.objects.filter(
                    project=project,
                    assign_to=user
                ).first()

                if not mapping:

                    raise serializers.ValidationError({
                        'project_id': 'You can create tasks only in projects assigned to you.'
                    })

                if self.instance is None and not attrs.get('developers'):

                    raise serializers.ValidationError({
                        'developers': 'Please assign at least one Developer to the task.'
                    })

                developer = attrs.get('developers')

                if developer and not mapping.developers.filter(
                    id=developer.id
                ).exists():

                    raise serializers.ValidationError({
                        'developers': 'Developer is not assigned to this project.'
                    })

                if attrs.get('team_leader'):

                    raise serializers.ValidationError({
                        'team_leader': 'Team Leaders cannot assign tasks to other Team Leaders.'
                    })

            # Existing SubTask completion validation
            if (
                self.instance
                and attrs.get('task_status', '').strip().lower() in [
                    'complete',
                    'completed'
                ]
            ):

                incomplete_subtasks = ProjectSubTask.objects.filter(
                    task=self.instance,
                    is_deleted=False
                ).exclude(
                    task_status__iexact='Complete'
                ).exclude(
                    task_status__iexact='Completed'
                )

                if incomplete_subtasks.exists():

                    raise serializers.ValidationError({
                        'task_status': (
                            'You cannot mark this task as Complete '
                            'until all its subtasks are completed.'
                        )
                    })

        return attrs

    def to_representation(self, instance):

        data = super().to_representation(instance)

        # Task Status ID and Name
        task_status = TaskStatus.objects.filter(
            name__iexact=instance.task_status
        ).first()

        data['task_status'] = (
            {
                'id': task_status.id,
                'name': task_status.name
            }
            if task_status
            else {
                'id': None,
                'name': instance.task_status
            }
        )

        if instance.modified_by is None:
            data.pop('modified_by', None)
            data.pop('updated_at', None)

        if not data.get('team_leader'):
            data['team_leader'] = []

        # Hide empty attachments
        if not data.get('attachments'):
            data.pop('attachments', None)

        request = self.context.get('request')

        if self.context.get('is_create_response'):
            data.pop('updated_at', None)

            if request:
                if 'developers' not in request.data:
                    data.pop('developers', None)

        return data

#37. Task Comment Serializer
class TaskCommentSerializer(serializers.ModelSerializer):

    task_id = serializers.PrimaryKeyRelatedField(
        source='task',
        queryset=ProjectTask.objects.all(),
        write_only=True,
        error_messages={
            'required': 'Please provide a task ID.',
            'does_not_exist': 'Task does not exist.',
            'incorrect_type': 'Task ID must be a valid integer.',
            'null': 'Task ID cannot be null.'
        }
    )

    task_title = serializers.CharField(
        source='task.task_title',
        read_only=True
    )

    user = ProjectUserSerializer(read_only=True)

    comment = serializers.CharField(
        error_messages={
            'required': 'Please provide a comment.',
            'invalid': 'Comment must be a valid string.',
            'blank': 'Comment cannot be blank.',
            'null': 'Comment cannot be null.'
        }
    )

    class Meta:
        model = TaskComment
        fields = [
            'id',
            'task_id',
            'task_title',
            'user',
            'comment',
            'created_at',
            'updated_at'
        ]

        read_only_fields = [
            'id',
            'user',
            'created_at',
            'updated_at'
        ]

    def validate(self, attrs):

        request = self.context.get('request')

        if request:
            profile = getattr(request.user, 'profile', None)
            role = profile.name if profile else ''

            if role == 'Client':
                raise serializers.ValidationError({
                    'comment': 'Clients do not have permission to add comments.'
                })

        return attrs

#38. Restore IDs Validation Serializer
class RestoreIDsSerializer(serializers.Serializer):

    ids = serializers.JSONField(required=False)

    def validate(self, attrs):

        ids = attrs.get('ids')

        if isinstance(ids, str):
            try:
                ids = json.loads(ids)
            except json.JSONDecodeError:
                ids = ids.split(',')

        if isinstance(ids, bool):
            raise serializers.ValidationError(
                'Valid IDs list is required.'
            )

        if isinstance(ids, int):
            ids = [ids]

        if not isinstance(ids, list) or not ids:
            raise serializers.ValidationError(
                'Valid IDs list is required.'
            )

        validated_ids = []

        for item in ids:
            if isinstance(item, bool):
                raise serializers.ValidationError(
                    'Valid IDs list is required.'
                )

            if isinstance(item, float) and not item.is_integer():
                raise serializers.ValidationError(
                    'Valid IDs list is required.'
                )

            try:
                item = int(item)
            except (ValueError, TypeError):
                raise serializers.ValidationError(
                    'Valid IDs list is required.'
                )

            if item <= 0:
                raise serializers.ValidationError(
                    'Valid IDs list is required.'
                )

            validated_ids.append(item)

        attrs['ids'] = validated_ids

        return attrs

#39.Task Comment List Query Parameter Validation
class TaskCommentListQuerySerializer(serializers.Serializer):

    task_id = serializers.CharField(
        required=False,
        allow_blank=True,
        error_messages={
            'invalid': 'task_id must be a valid string.',
            'null': 'task_id cannot be null.'
        }
    )

    def validate_task_id(self, value):
        if value and (not value.isdigit() or int(value) <= 0):
            raise serializers.ValidationError('Invalid task_id.')
        return value

# 40. Master Data CRUD Base Serializer
class MasterDataCRUDSerializer(serializers.ModelSerializer):

    name = serializers.CharField(
        required=True,
        allow_blank=False,
        max_length=100,
        error_messages={
            'required': 'Please provide a name.',
            'invalid': 'Name must be a valid string.',
            'blank': 'Name cannot be blank.',
            'null': 'Name cannot be null.',
            'max_length': 'Name cannot contain more than 100 characters.'
        }
    )

    is_active = serializers.BooleanField(required=False)

    class Meta:
        fields = [
            'id',
            'name',
            'is_active',
            'is_default',
            'created_by',
            'modified_by',
            'created_at',
            'updated_at'
        ]

        read_only_fields = [
            'id',
            'is_default',
            'created_by',
            'modified_by',
            'created_at',
            'updated_at'
        ]

    def validate_name(self, value):

        value = value.strip()

        if not value:
            raise serializers.ValidationError(
                'Name cannot be blank.'
            )

        queryset = self.Meta.model.objects.filter(
            name__iexact=value
        )

        if self.instance:
            queryset = queryset.exclude(pk=self.instance.pk)

        if queryset.exists():
            raise serializers.ValidationError(
                'This name already exists.'
            )

        return value

    def create(self, validated_data):

        request = self.context.get('request')

        profile = getattr(request.user, 'profile', None) if request else None
        role = profile.name if profile else ''

        validated_data['is_default'] = role in [
            'Super Admin',
            'Admin'
        ]

        return super().create(validated_data)

    def to_representation(self, instance):

        data = super().to_representation(instance)

        if instance.modified_by_id is None:
            data.pop('modified_by', None)
            data.pop('updated_at', None)

        return data

#41. Project Type CRUD Serializer
class ProjectTypeCRUDSerializer(MasterDataCRUDSerializer):

    class Meta(MasterDataCRUDSerializer.Meta):
        model = ProjectType

#42. Project Status CRUD Serializer
class ProjectStatusCRUDSerializer(MasterDataCRUDSerializer):

    class Meta(MasterDataCRUDSerializer.Meta):
        model = ProjectStatus

#43. Task Status CRUD Serializer
class TaskStatusCRUDSerializer(MasterDataCRUDSerializer):

    class Meta(MasterDataCRUDSerializer.Meta):
        model = TaskStatus

#44. ProjectPercentageSerializer
class ProjectPercentageSerializer(serializers.ModelSerializer):

    project_id = serializers.IntegerField(source='id', read_only=True)
    project_name = serializers.CharField(source='project_title', read_only=True)

    total_subtasks = serializers.IntegerField(read_only=True)
    completed_subtasks = serializers.IntegerField(read_only=True)

    remaining_subtasks = serializers.SerializerMethodField()
    completion_percentage = serializers.SerializerMethodField()

    class Meta:
        model = Project
        fields = [
            'project_id',
            'project_name',
            'total_subtasks',
            'completed_subtasks',
            'remaining_subtasks',
            'completion_percentage'
        ]

    def get_remaining_subtasks(self, obj):
        return obj.total_subtasks - obj.completed_subtasks

    def get_completion_percentage(self, obj):
        if obj.total_subtasks == 0:
            return 0.0

        return round(
            (obj.completed_subtasks / obj.total_subtasks) * 100,
            2
        )



#45. ProjectSubTaskSerializer
class ProjectSubTaskSerializer(serializers.ModelSerializer):

    action = serializers.CharField(
        required=False,
        write_only=True,
        error_messages={
            'invalid': 'Action must be a valid string.',
            'blank': 'Action cannot be blank.',
            'null': 'Action cannot be null.'
        }
    )

    task_id = serializers.PrimaryKeyRelatedField(
        source='task',
        queryset=ProjectTask.objects.all(),
        write_only=True,
        required=True,
        allow_null=False,
        error_messages={
            'required': 'Please provide a task ID.',
            'does_not_exist': 'Task does not exist.',
            'incorrect_type': 'Task ID must be a valid integer.',
            'null': 'Task ID cannot be null.'
        }
    )

    task = serializers.SerializerMethodField()

    developer = TaskUserRelatedField(
        queryset=User.objects.all(),
        required=True,
        error_messages={
            'required': 'Please provide a Developer ID.',
            'does_not_exist': 'Developer does not exist.',
            'incorrect_type': 'Developer ID must be a valid integer.'
        }
    )

    comment_id = serializers.PrimaryKeyRelatedField(
        source='comment',
        queryset=TaskComment.objects.all(),
        required=False,
        allow_null=True,
        error_messages={
            'does_not_exist': 'Comment does not exist.',
            'incorrect_type': 'Comment ID must be a valid integer.'
        }
    )

    comment = serializers.SerializerMethodField()

    sub_task_title = serializers.CharField(
        error_messages={
            'required': 'Please provide a sub task title.',
            'invalid': 'Sub task title must be a valid string.',
            'blank': 'Sub task title cannot be blank.',
            'null': 'Sub task title cannot be null.'
        }
    )

    completion_date = serializers.DateField(
        required=False,
        allow_null=True,
        error_messages={
            'invalid': 'Invalid completion date. Use YYYY-MM-DD.'
        }
    )

    deadline_date = serializers.DateField(
        required=True,
        allow_null=False,
        error_messages={
            'required': 'Please provide deadline date.',
            'invalid': 'Invalid deadline date. Use YYYY-MM-DD.',
            'null': 'Deadline date cannot be null.'
        }
    )

    start_date = serializers.DateField(
        required=False,
        allow_null=True,
        error_messages={
            'invalid': 'Invalid start date. Use YYYY-MM-DD.'
        }
    )

    task_status = serializers.CharField(
        required=True,
        allow_null=False,
        error_messages={
            'required': 'Please provide task status.',
            'invalid': 'Task status must be a valid string or ID.',
            'blank': 'Task status cannot be blank.',
            'null': 'Task status cannot be null.'
        }
    )

    created_by = ProjectUserSerializer(read_only=True)
    modified_by = ProjectUserSerializer(read_only=True)

    class Meta:
        model = ProjectSubTask

        fields = [
            'id',
            'action',
            'sub_task_title',
            'task',
            'task_id',
            'developer',
            'comment',
            'comment_id',
            'completion_date',
            'deadline_date',
            'task_status',
            'start_date',
            'created_by',
            'modified_by',
            'created_at',
            'updated_at'
        ]

        read_only_fields = [
            'id',
            'created_by',
            'modified_by',
            'created_at',
            'updated_at'
        ]

    def get_task(self, obj):

        if not obj.task:
            return None

        data = {
            'id': obj.task.id,
            'task_title': obj.task.task_title,
            'project_id': obj.task.project_id,
            'project_title': obj.task.project.project_title,
        }

        team_leaders = obj.task.team_leader.all()

        if team_leaders.exists():
            data['team_leader'] = [
                {
                    'id': leader.id,
                    'username': leader.username,
                    'first_name': leader.first_name,
                    'last_name': leader.last_name,
                    'email': leader.email
                }
                for leader in team_leaders
            ]

        return data

    def get_comment(self, obj):

        if not obj.comment:
            return None

        return {
            'id': obj.comment.id,
            'comment': obj.comment.comment,
            'user_id': obj.comment.user_id
        }

    def to_representation(self, instance):

        data = super().to_representation(instance)

        if instance.modified_by_id is None:
            data.pop('updated_at', None)

        return {
            key: value
            for key, value in data.items()
            if value is not None
        }

    def validate_sub_task_title(self, value):

        value = value.strip()

        queryset = ProjectSubTask.objects.filter(
            sub_task_title__iexact=value
        )

        if self.instance:
            queryset = queryset.exclude(
                id=self.instance.id
            )

        if queryset.exists():
            raise serializers.ValidationError(
                'Subtask title already exists. Please use a unique title.'
            )

        return value

    def validate_developer(self, developer):

        if (
            not developer.profile
            or developer.profile.name.strip().lower() != 'developer'
        ):
            raise serializers.ValidationError(
                f"User {developer.id} must have Developer role."
            )

        if developer.status != 'Active':
            raise serializers.ValidationError(
                f"User {developer.id} is inactive."
            )

        return developer

    def validate_task_status(self, value):

        value = str(value).strip()

        if not value:
            raise serializers.ValidationError(
                'Task status cannot be blank.'
            )

        if value.isdigit():

            task_status = TaskStatus.objects.filter(
                id=int(value)
            ).first()

        else:

            task_status = TaskStatus.objects.filter(
                name__iexact=value
            ).first()

        if not task_status:
            raise serializers.ValidationError(
                'Invalid task status. Please provide a valid status ID or name.'
            )

        return task_status.name

    def validate(self, attrs):

        action = attrs.get('action')

        if action is not None:
            action = action.strip().lower()

            if action != 'delete':
                raise serializers.ValidationError({
                    'action': 'Invalid action. Only delete is allowed.'
                })

            attrs['action'] = action
            return attrs

        request = self.context.get('request')

        task = attrs.get(
            'task',
            self.instance.task if self.instance else None
        )

        developer = attrs.get(
            'developer',
            self.instance.developer if self.instance else None
        )

        comment = attrs.get(
            'comment',
            self.instance.comment if self.instance else None
        )

        if comment and task and comment.task_id != task.id:
            raise serializers.ValidationError({
                'comment_id': 'Comment must belong to the selected Task.'
            })

        if request and request.user.is_authenticated:

            user = request.user
            profile = getattr(user, 'profile', None)
            role = profile.name if profile else ''

            # CREATE VALIDATION
            if self.instance is None and role not in [
                'Super Admin',
                'Admin',
                'Manager',
                'Team Leader',
                'Developer'
            ]:
                raise serializers.ValidationError({
                    'task_id': (
                        'Only Super Admin, Admin, Manager, '
                        'Team Leaders and Developers can create SubTasks.'
                    )
                })

            # UPDATE VALIDATION
            if self.instance is not None:

                incoming_fields = set(self.initial_data.keys())

                if role == 'Super Admin':
                    pass

                elif role == 'Admin':

                    creator_profile = (
                        self.instance.created_by.profile
                        if self.instance.created_by else None
                    )

                    creator_role = (
                        creator_profile.name
                        if creator_profile else ''
                    )

                    if creator_role == 'Super Admin':
                        raise serializers.ValidationError({
                            'error': (
                                'You cannot update Super Admin-created SubTasks.'
                            )
                        })

                elif role == 'Manager':

                    if self.instance.created_by_id != user.id:

                        if (
                            self.instance.task.project.assigned_manager_id
                            != user.id
                        ):
                            raise serializers.ValidationError({
                                'error': (
                                    'You can update only SubTasks '
                                    'in your assigned projects.'
                                )
                            })

                        allowed_fields = {'task_status'}

                        if not incoming_fields.issubset(allowed_fields):
                            raise serializers.ValidationError({
                                'error': (
                                    'You can update only Task Status '
                                    'of this SubTask.'
                                )
                            })

                elif role == 'Team Leader':

                    if self.instance.created_by_id != user.id:
                        raise serializers.ValidationError({
                            'error': (
                                'You can update only SubTasks created by you.'
                            )
                        })

                elif role == 'Developer':

                    # Developer's own-created SubTask: Full Update
                    if self.instance.created_by_id == user.id:
                        pass

                    else:
                        # Other assigned SubTasks: Status-only Update
                        if self.instance.developer_id != user.id:
                            raise serializers.ValidationError({
                                'error': (
                                    'You can update only SubTasks assigned to you.'
                                )
                            })

                        allowed_fields = {'task_status'}

                        if not incoming_fields.issubset(allowed_fields):
                            raise serializers.ValidationError({
                                'error': (
                                    'You can update only Task Status '
                                    'of your assigned SubTask.'
                                )
                            })

                else:
                    raise serializers.ValidationError({
                        'error': (
                            'You do not have permission to update this SubTask.'
                        )
                    })

            if task:

                project = task.project

                # Admin cannot create in Super Admin-created projects
                if role == 'Admin' and self.instance is None:

                    if (
                        project.created_by
                        and project.created_by.profile
                        and project.created_by.profile.name.lower()
                        == 'super admin'
                    ):
                        raise serializers.ValidationError({
                            'task_id': (
                                'You cannot create SubTasks '
                                'in Super Admin projects.'
                            )
                        })

                # Manager: Only assigned projects
                elif role == 'Manager':

                    if project.assigned_manager_id != user.id:
                        raise serializers.ValidationError({
                            'task_id': (
                                'You can create or update SubTasks '
                                'only in your assigned projects.'
                            )
                        })

                # Team Leader: Only mapped projects and assigned Tasks
                elif role == 'Team Leader':

                    is_mapped = ProjectMapping.objects.filter(
                        project_id=task.project_id,
                        assign_to=user
                    ).exists()

                    if not is_mapped:
                        raise serializers.ValidationError({
                            'task_id': (
                                'You can create SubTasks '
                                'only in your mapped projects.'
                            )
                        })

                    if not task.team_leader.filter(
                        id=user.id
                    ).exists():
                        raise serializers.ValidationError({
                            'task_id': (
                                'You can create SubTasks only '
                                'in your assigned tasks.'
                            )
                        })

                # Developer: Create only in assigned Tasks
                elif role == 'Developer' and self.instance is None:

                    if not task.developers.filter(
                        id=user.id
                    ).exists():
                        raise serializers.ValidationError({
                            'task_id': (
                                'You can create SubTasks '
                                'only in your assigned tasks.'
                            )
                        })

            # Developer assignment validation
            # Check Developer against the selected Task, not ProjectMapping
            if task and developer:

                is_developer_assigned = task.developers.filter(
                    id=developer.id
                ).exists()

                if not is_developer_assigned:
                    raise serializers.ValidationError({
                        'developer': (
                            'Developer is not assigned to this task.'
                        )
                    })

        return attrs


class PermissionDetailSerializer(serializers.ModelSerializer):

    permission = serializers.CharField(
        source='codename',
        read_only=True
    )

    class Meta:
        model = Permission
        fields = ['id', 'permission']


class ProfilePermissionSerializer(serializers.Serializer):

    permission = PermissionDetailSerializer(
        many=True,
        read_only=True
    )




# class ProfilePermissionSerializer(serializers.Serializer):

#     permissions = serializers.ListField(
#         child=serializers.CharField(
#             allow_blank=False,
#             trim_whitespace=True
#         ),
#         required=True,
#         allow_empty=True,
#         error_messages={
#             'required': 'Please provide permissions.',
#             'not_a_list': 'Permissions must be a list.'
#         }
#     )

#     def validate_permissions(self, value):

#         if len(value) != len(set(value)):
#             raise serializers.ValidationError(
#                 "Duplicate permissions are not allowed."
#             )

#         permission_objects = []

#         for codename in value:
#             try:
#                 permission = Permission.objects.get(
#                     codename=codename,
#                     content_type__app_label='users'
#                 )
#             except Permission.DoesNotExist:
#                 raise serializers.ValidationError(
#                     f"Permission '{codename}' does not exist."
#                 )

#             permission_objects.append(permission)

#         return permission_objects


# Issue Serializer
class IssueSerializer(serializers.ModelSerializer):

    class Meta:
        model = Issue

        fields = [
            'id',
            'title',
            'description',
            'project',
            'task',
            'subtask',
            'developer',
            'status',
            'priority',
            'resolved_at',
            'created_by',
            'modified_by',
            'created_at',
            'updated_at',
        ]

        read_only_fields = [
            'id',
            'resolved_at',
            'created_by',
            'modified_by',
            'created_at',
            'updated_at',
        ]

    def create(self, validated_data):

        # Create Issue first
        issue = super().create(validated_data)

        developer = issue.developer

        # Get Developer's primary email
        recipient_email = developer.email

        if not recipient_email:
            primary_email = developer.communications.filter(
                is_primary_email=True
            ).first()

            if primary_email:
                recipient_email = primary_email.email

        # Send email to assigned Developer
        if recipient_email:

            subject = f"New Issue Assigned: {issue.title}"

            message = f"""
Hello {developer.first_name or developer.username},

A new issue has been assigned to you.

Issue Details:

Title: {issue.title}

Description: {issue.description}

Project: {issue.project.project_title}

Task: {issue.task.task_title}

SubTask: {issue.subtask.sub_task_title}

Priority: {issue.priority}

Status: {issue.status}

Please check the issue and take the necessary action.

Regards,
User Management Team
"""

            try:

                send_mail(
                    subject=subject,
                    message=message,
                    from_email=settings.DEFAULT_FROM_EMAIL,
                    recipient_list=[recipient_email],
                    fail_silently=False
                )

            except Exception:

                logger.exception(
                    "Issue email notification failed for Issue ID %s",
                    issue.id
                )

        return issue

    def validate(self, attrs):

        request = self.context.get('request')
        user = request.user if request else None

        if not user or not user.is_authenticated:
            raise serializers.ValidationError(
                "Authentication required."
            )

        # Check add permission
        if self.instance is None:

            if not user.has_perm('users.add_issue'):
                raise serializers.ValidationError(
                    "You do not have permission to create an issue."
                )

        # Check change permission
        else:

            if not user.has_perm('users.change_issue'):
                raise serializers.ValidationError(
                    "You do not have permission to update an issue."
                )

            # Assigned user can update only status
            if self.instance.developer_id == user.id:

                allowed_fields = {'status'}

                extra_fields = set(attrs.keys()) - allowed_fields

                if extra_fields:
                    raise serializers.ValidationError(
                        "You can only update the status of your assigned issue."
                    )

        # Get project
        project = attrs.get(
            'project',
            self.instance.project if self.instance else None
        )

        # Get task
        task = attrs.get(
            'task',
            self.instance.task if self.instance else None
        )

        # Get subtask
        subtask = attrs.get(
            'subtask',
            self.instance.subtask if self.instance else None
        )

        # Get developer
        developer = attrs.get(
            'developer',
            self.instance.developer if self.instance else None
        )

        # Validate task belongs to selected project
        if project and task and task.project_id != project.id:
            raise serializers.ValidationError({
                'task': 'Selected task does not belong to this project.'
            })

        # Validate subtask belongs to selected task
        if subtask and task and subtask.task_id != task.id:
            raise serializers.ValidationError({
                'subtask': 'Selected subtask does not belong to this task.'
            })

        return attrs