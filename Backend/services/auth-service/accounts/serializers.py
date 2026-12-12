from django.contrib.auth import get_user_model
from rest_framework import serializers
from rest_framework_simplejwt.serializers import TokenObtainPairSerializer

User = get_user_model()

class UserProfileSerializer(serializers.ModelSerializer):
    class Meta:
        model = User
        fields = ["id","email","full_name","role","created_at"]
        read_only_fields = fields


class RegisterSerializer(serializers.ModelSerializer):
    password = serializers.CharField(write_only = True)

    class Meta:
        model = User
        fields = ["id","email","full_name","role","password"]
        read_only_fields = ["id","role"]

    def create(self,validated_data):
        return User.objects.create_user(
            role = User.Role.CUSTOMER,
            **validated_data,
            )

class AdminCreateUserSerializer(serializers.ModelSerializer):

    password = serializers.CharField(write_only = True,min_length = 6)

    class Meta:
        model = User
        fields = ["id","email","full_name","role","password"]
        read_only_fields = ["id"]

    def create(self,validated_data):
        return User.objects.create_user(**validated_data)

class CustomTokenObtainPairSerializer(TokenObtainPairSerializer):
    @classmethod
    def get_token(cls, user):
        token = super().get_token(user)
        token["role"] = user.role
        token["email"] = user.email
        token["full_name"] = user.full_name
        return token

    def validate(self, attrs):
        data = super().validate(attrs)
        data["user"] = UserProfileSerializer(self.user).data
        return data