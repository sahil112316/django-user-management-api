from django.db import models
from django.conf import settings
from django.contrib.auth.models import AbstractUser
from django.contrib.auth.models import Permission

#Default Profile
def get_default_profile():
    return {"role": "Standard","is_active": True,"is_default": True}

#Basemodel
class BaseModel(models.Model):

    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='%(class)s_created')
    modified_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='%(class)s_modified')
    created_at = models.DateTimeField(auto_now_add=True, null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True, null=True, blank=True)

    class Meta:
        abstract = True

#UserModel
class User(AbstractUser, BaseModel):

    username = models.CharField(max_length=150, unique=True, null=True, blank=True)
    profiles = models.JSONField(default=get_default_profile, null=True, blank=True)
    is_client = models.BooleanField(default=False, db_index=True)
    profile = models.ForeignKey('Profile', on_delete=models.PROTECT, null=True, blank=True, related_name='users')
    date_of_birth = models.DateField(null=True, blank=True)
    gender = models.CharField(max_length=10, choices=[('Male', 'Male'), ('Female', 'Female'), ('Other', 'Other')], null=True, blank=True)
    image = models.ImageField(upload_to='profile_images/', null=True, blank=True)
    blood_group = models.CharField(max_length=3, choices=[('A+', 'A+'), ('A-', 'A-'), ('B+', 'B+'), ('B-', 'B-'), ('AB+', 'AB+'), ('AB-', 'AB-'), ('O+', 'O-')], null=True, blank=True)
    emergency_contact_name = models.CharField(max_length=100, null=True, blank=True)
    emergency_contact_number = models.CharField(max_length=15, null=True, blank=True)
    emergency_contact_relationship = models.CharField(max_length=50, null=True, blank=True)
    status = models.CharField(max_length=10, choices=[('Active', 'Active'), ('Inactive', 'Inactive')], default='Active', null=True, blank=True)
    is_deleted = models.BooleanField(default=False)
    email = models.EmailField(unique=True, null=True, blank=True)
    otp = models.CharField(max_length=6, null=True, blank=True, default='')
    is_otp_used = models.BooleanField(default=False)
    otp_expires_at = models.DateTimeField(null=True, blank=True)
    otp_request_timestamps = models.JSONField(default=list, null=True, blank=True)

#Client Model   
class Client(BaseModel):

    first_name = models.CharField(max_length=50, null=True, blank=True)
    last_name = models.CharField(max_length=50, null=True, blank=True)
    address = models.TextField(null=True, blank=True)
    country = models.CharField(max_length=50, null=True, blank=True)
    contact_no = models.CharField(max_length=15, null=True, blank=True)
    email_id = models.EmailField(unique=True, null=True, blank=True)
    status = models.CharField(max_length=10,choices=[('Active', 'Active'), ('Inactive', 'Inactive')],default='Active',null=True,blank=True)
 
    def __str__(self):
        return f"{self.first_name} {self.last_name}"

# ProjectModel
class Project(BaseModel):

    project_title = models.CharField(max_length=150)
    description = models.TextField(blank=True, null=True)
    project_type_master = models.ForeignKey('ProjectType',on_delete=models.PROTECT,null=True,blank=True,related_name='projects')
    start_date = models.DateField(auto_now_add=True)
    date_of_completion = models.DateField(null=True, blank=True)
    project_status_master = models.ForeignKey('ProjectStatus',on_delete=models.PROTECT,null=True,blank=True,related_name='projects')
    status = models.CharField(max_length=10,choices=[('Active', 'Active'),('Inactive', 'Inactive')],default='Active',null=True,blank=True)
    client = models.ForeignKey(Client,on_delete=models.CASCADE,null=True,blank=True,related_name='projects')
    user_client = models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.SET_NULL,null=True,blank=True,related_name='user_client_projects',limit_choices_to={'profile__name': 'Client'})
    assigned_manager = models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.SET_NULL,null=True,blank=True,related_name='managed_projects',limit_choices_to={'profile__name': 'Manager'})
    is_deleted = models.BooleanField(default=False)

    def __str__(self):
        return self.project_title if self.project_title else "Project"

# ProjectMapping Model
class ProjectMapping(BaseModel):

    project = models.ForeignKey(Project,on_delete=models.CASCADE,related_name='project_mappings')
    assign_to = models.ManyToManyField(User,related_name='mapped_projects')
    developers = models.ManyToManyField(User,related_name='assigned_projects',blank=True)
    developer_assignments = models.JSONField(default=dict,blank=True)

# ProjectAttachment Model
class ProjectAttachment(models.Model):

    project = models.ForeignKey(Project,on_delete=models.CASCADE,related_name='attachments',null=True,blank=True)
    task = models.ForeignKey('ProjectTask',on_delete=models.CASCADE,related_name='attachments',null=True,blank=True)
    attachment = models.FileField(upload_to='project_attachments/')
    uploaded_by = models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.SET_NULL,null=True,blank=True,related_name='uploaded_project_attachments')
    uploaded_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        if self.task:
            return f"Attachment for Task: {self.task.task_title}"

        return f"Attachment for Project: {self.project}"

# ProjectTask Model
class ProjectTask(BaseModel):

    task_title = models.CharField(max_length=255)
    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name='tasks')
    developers = models.ManyToManyField(settings.AUTH_USER_MODEL, related_name='assigned_project_tasks')
    team_leader = models.ManyToManyField(settings.AUTH_USER_MODEL, related_name='led_project_tasks', blank=True)
    start_date = models.DateField(auto_now_add=True)
    completion_date = models.DateField(null=True, blank=True)
    deadline_date = models.DateField()
    task_status = models.CharField(max_length=100, default='Pending')
    description = models.TextField(null=True, blank=True)
    is_deleted = models.BooleanField(default=False)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['project', 'task_title'], name='unique_task_title_per_project')
        ]

    def __str__(self):
        return self.task_title
    
# ProjectType Model
class ProjectType(BaseModel):
    name = models.CharField(max_length=100, unique=True)
    is_active = models.BooleanField(default=True)
    is_default = models.BooleanField(default=False)

    def __str__(self):
        return self.name

#  ProjectStatus Model
class ProjectStatus(BaseModel):
    name = models.CharField(max_length=100, unique=True)
    is_active = models.BooleanField(default=True)
    is_default = models.BooleanField(default=False)

    def __str__(self):
        return self.name

# TaskStatus
class TaskStatus(BaseModel):
    name = models.CharField(max_length=100, unique=True)
    is_active = models.BooleanField(default=True)
    is_default = models.BooleanField(default=False)

    def __str__(self):
        return self.name

# Task Comment Model
class TaskComment(BaseModel):

    task = models.ForeignKey(ProjectTask, on_delete=models.CASCADE, related_name='comments')
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='task_comments')
    comment = models.TextField()

    def __str__(self):
        return f"Comment on {self.task.task_title}"

# . Profile QuerySet
class ProfileQuerySet(models.QuerySet):
    pass

# Profile Model
class Profile(BaseModel):

    DEFAULT_PROFILES = [
        'Super Admin',
        'Admin',
        'Manager',
        'Team Leader',
        'Developer',
        'Human Resource',
    ]

    name = models.CharField(max_length=100, unique=True)
    profile_data = models.JSONField(default=get_default_profile, blank=True)
    description = models.TextField(null=True, blank=True)
    status = models.CharField(
        max_length=10,
        choices=[
            ('Active', 'Active'),
            ('Inactive', 'Inactive')
        ],
        default='Active'
    )
    is_default = models.BooleanField(default=False)

    permissions = models.ManyToManyField(
        Permission,
        blank=True,
        related_name='profiles'
    )

    objects = ProfileQuerySet.as_manager()

    class Meta:
        permissions = [
            ('assign_team_leader', 'Can assign team leader'),
            ('remove_team_leader', 'Can remove team leader'),
            ('assign_developer', 'Can assign developer'),
            ('remove_developer', 'Can remove developer'),
            ('upload_task_attachment', 'Can upload task attachment'),
            ('restore_user', 'Can restore user'),
            ('restore_client', 'Can restore client'),
            ('restore_project', 'Can restore project'),
            ('bulk_update', 'Can perform bulk update'),
            ('bulk_delete', 'Can perform bulk delete'),
            ('view_project_percentage', 'Can view project percentage'),
        ]

    def __str__(self):
        return f"{self.name} - {self.profile_data.get('role', self.name)}"

# Project SubTask Model
class ProjectSubTask(BaseModel):

    task = models.ForeignKey(ProjectTask,on_delete=models.CASCADE,related_name='sub_tasks')
    developer = models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.CASCADE,related_name='assigned_sub_tasks',limit_choices_to={'profile__name': 'Developer'})
    comment = models.ForeignKey('TaskComment',on_delete=models.SET_NULL,null=True,blank=True,related_name='sub_tasks')
    sub_task_title = models.CharField(max_length=255)
    start_date = models.DateField(auto_now_add=True)
    completion_date = models.DateField(null=True, blank=True)
    deadline_date = models.DateField()
    task_status = models.CharField(max_length=100, default='Pending')
    is_deleted = models.BooleanField(default=False)

    def __str__(self):
        return self.sub_task_title

# UserCommunication
class UserCommunication(BaseModel):

    user = models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.CASCADE,related_name='communications')
    email = models.EmailField(null=True, blank=True)
    phone = models.CharField(max_length=15, null=True, blank=True)
    is_primary = models.BooleanField(default=False)

    class Meta:
        db_table = 'user_communication'
        constraints = [
            models.UniqueConstraint(
                fields=['user'],
                condition=models.Q(
                    is_primary=True,
                    email__isnull=False
                ),
                name='unique_primary_user_email'
            ),
            models.UniqueConstraint(
                fields=['user'],
                condition=models.Q(
                    is_primary=True,
                    phone__isnull=False
                ),
                name='unique_primary_user_phone'
            ),
        ]

    def __str__(self):
        return f"{self.user.username} - {self.email or self.phone}"

# UserAddress
class UserAddress(BaseModel):

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='addresses'
    )

    communication = models.OneToOneField(
        UserCommunication,
        on_delete=models.CASCADE,
        related_name='address',
        null=True,
        blank=True
    )

    address_line_1 = models.CharField(max_length=255)
    address_line_2 = models.CharField(max_length=255, null=True, blank=True)
    city = models.CharField(max_length=100)
    state = models.CharField(max_length=100)
    country = models.CharField(max_length=100)
    nationality = models.CharField(max_length=100, null=True, blank=True)
    postal_code = models.CharField(max_length=20)
    is_primary = models.BooleanField(default=False)

    class Meta:
        db_table = 'user_address'
        constraints = [
            models.UniqueConstraint(
                fields=['user'],
                condition=models.Q(is_primary=True),
                name='unique_primary_address_per_user'
            ),
        ]

    def __str__(self):
        return f"{self.user.username} - {self.city} - {self.country}"




# Issue Model
class Issue(BaseModel):

    STATUS_CHOICES = [
        ('Open', 'Open'),
        ('In Progress', 'In Progress'),
        ('Resolved', 'Resolved'),
    ]

    PRIORITY_CHOICES = [
        ('Medium', 'Medium'),
        ('High', 'High'),
    ]

    title = models.CharField(
        max_length=255,
        unique=True
    )

    description = models.TextField()

    project = models.ForeignKey(
        Project,
        on_delete=models.CASCADE,
        related_name='issues'
    )

    task = models.ForeignKey(
        ProjectTask,
        on_delete=models.CASCADE,
        related_name='issues'
    )

    subtask = models.ForeignKey(
        ProjectSubTask,
        on_delete=models.CASCADE,
        related_name='issues',
        null=True,
        blank=True
    )

    developer = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='assigned_issues'
    )

    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default='Open'
    )

    priority = models.CharField(
        max_length=10,
        choices=PRIORITY_CHOICES,
        default='Medium'
    )

    resolved_at = models.DateTimeField(
        null=True,
        blank=True
    )

    def save(self, *args, **kwargs):

        from django.utils import timezone

        if self.status == 'Resolved':
            if not self.resolved_at:
                self.resolved_at = timezone.now()
        else:
            self.resolved_at = None

        super().save(*args, **kwargs)

    def __str__(self):
        return self.title
