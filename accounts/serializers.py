from rest_framework import serializers

from .models import User


class UserSerializer(serializers.ModelSerializer):
    password = serializers.CharField(write_only=True, min_length=8)

    class Meta:
        model = User
        fields = [
            "id", "username", "email", "first_name", "last_name",
            "password", "role", "branch", "is_active",
        ]
        read_only_fields = ["id"]
        extra_kwargs = {"password": {"required": False}}

    def validate(self, attrs):
        actor = self.context["request"].user
        role = attrs.get("role", getattr(self.instance, "role", User.Role.STAFF))

        if actor.role == User.Role.BRANCH_ADMIN:
            if role != User.Role.STAFF:
                raise serializers.ValidationError(
                    {"role": "Branch admins can only manage staff accounts."}
                )
            attrs["branch"] = actor.branch  # force their own branch

        branch = attrs.get("branch", getattr(self.instance, "branch", None))
        if role != User.Role.SUPER_ADMIN and branch is None:
            raise serializers.ValidationError(
                {"branch": "Branch admins and staff must belong to a branch."}
            )
        return attrs

    def validate_password(self, value):
        from django.contrib.auth.password_validation import validate_password
        validate_password(value)
        return value

    def create(self, validated_data):
        password = validated_data.pop("password", None)
        if not password:
            raise serializers.ValidationError({"password": "This field is required."})
        return User.objects.create_user(password=password, **validated_data)

    def update(self, instance, validated_data):
        password = validated_data.pop("password", None)
        user = super().update(instance, validated_data)
        if password:
            user.set_password(password)
            user.save(update_fields=["password"])
        return user