"""钉钉开放平台订阅事件的类型化事件类与注册表。"""

from typing import Any, ClassVar, Literal

from pydantic import Field

from .event import SubscriptionEvent


class ChatMemberEvent(SubscriptionEvent):
    """群成员增减事件（chat_add_member / chat_remove_member）。"""

    time_stamp: int | None = Field(None, alias="timeStamp")
    chat_id: str | None = Field(None, alias="chatId")
    open_conversation_id: str | None = Field(None, alias="openConversationId")
    user_ids: list[str] = Field(default_factory=list, alias="userId")
    union_ids: list[str] = Field(default_factory=list, alias="unionId")
    operator: str | None = None
    operator_union_id: str | None = Field(None, alias="operatorUnionId")


class ChatAddMemberEvent(ChatMemberEvent):
    EVENT_NAME: ClassVar[str] = "chat_add_member"
    event_type: Literal["chat_add_member"] = "chat_add_member"


class ChatRemoveMemberEvent(ChatMemberEvent):
    EVENT_NAME: ClassVar[str] = "chat_remove_member"
    event_type: Literal["chat_remove_member"] = "chat_remove_member"


class ChatUpdateOwnerEvent(SubscriptionEvent):
    EVENT_NAME: ClassVar[str] = "chat_update_owner"
    event_type: Literal["chat_update_owner"] = "chat_update_owner"

    owner: str | None = None
    time_stamp: int | None = Field(None, alias="timeStamp")
    operator_union_id: str | None = Field(None, alias="operatorUnionId")
    open_conversation_id: str | None = Field(None, alias="openConversationId")


class ChatUpdateTitleEvent(SubscriptionEvent):
    EVENT_NAME: ClassVar[str] = "chat_update_title"
    event_type: Literal["chat_update_title"] = "chat_update_title"

    title: str | None = None
    chat_id: str | None = Field(None, alias="chatId")
    operator: str | None = None
    operator_union_id: str | None = Field(None, alias="operatorUnionId")
    open_conversation_id: str | None = Field(None, alias="openConversationId")


class ChatLifecycleEvent(SubscriptionEvent):
    """群解散或成员退群事件（chat_quit / chat_disband）。"""

    time_stamp: int | None = Field(None, alias="timeStamp")
    chat_id: str | None = Field(None, alias="chatId")
    operator: str | None = None
    operator_union_id: str | None = Field(None, alias="operatorUnionId")
    open_conversation_id: str | None = Field(None, alias="openConversationId")


class ChatQuitEvent(ChatLifecycleEvent):
    EVENT_NAME: ClassVar[str] = "chat_quit"
    event_type: Literal["chat_quit"] = "chat_quit"


class ChatDisbandEvent(ChatLifecycleEvent):
    EVENT_NAME: ClassVar[str] = "chat_disband"
    event_type: Literal["chat_disband"] = "chat_disband"


class RobotMessageStatusEvent(SubscriptionEvent):
    """机器人消息撤回与已读事件（robot_msg_recall / robot_msg_read）。"""

    union_id: str | None = Field(None, alias="unionId")
    operate_time: str | int | None = Field(None, alias="operatTime")
    robot_code: str | None = Field(None, alias="robotCode")
    open_conversation_id: str | None = Field(None, alias="openConversationId")
    user_id: str | None = Field(None, alias="userId")
    process_query_key: str | None = Field(None, alias="processQueryKey")


class RobotMessageRecallEvent(RobotMessageStatusEvent):
    EVENT_NAME: ClassVar[str] = "robot_msg_recall"
    event_type: Literal["robot_msg_recall"] = "robot_msg_recall"


class RobotMessageReadEvent(RobotMessageStatusEvent):
    EVENT_NAME: ClassVar[str] = "robot_msg_read"
    event_type: Literal["robot_msg_read"] = "robot_msg_read"


class ChatTemplateChangeEvent(SubscriptionEvent):
    EVENT_NAME: ClassVar[str] = "chat_template_change"
    event_type: Literal["chat_template_change"] = "chat_template_change"

    template_id: str | None = Field(None, alias="templateId")
    status: str | None = None
    changed_time_stamp: int | None = Field(None, alias="changedTimeStamp")
    open_conversation_id: str | None = Field(None, alias="openConversationId")
    operator: str | None = None


class CoolAppEvent(SubscriptionEvent):
    """酷应用安装与卸载事件。"""

    cool_app_code: str | None = Field(None, alias="coolAppCode")
    robot_code: str | None = Field(None, alias="robotCode")
    open_conversation_id: str | None = Field(None, alias="openConversationId")
    open_conversation_corp_id: str | None = Field(None, alias="openConversationCorpId")
    operate_time: str | int | None = Field(None, alias="operateTime")
    operator: str | None = None


class CoolAppInstallEvent(CoolAppEvent):
    EVENT_NAME: ClassVar[str] = "im_cool_app_install"
    event_type: Literal["im_cool_app_install"] = "im_cool_app_install"


class CoolAppUninstallEvent(CoolAppEvent):
    EVENT_NAME: ClassVar[str] = "im_cool_app_uninstall"
    event_type: Literal["im_cool_app_uninstall"] = "im_cool_app_uninstall"


class SingleChatCoolAppEvent(CoolAppEvent):
    """单聊酷应用安装与卸载事件。"""

    single_chat_other_user_id: str | None = Field(None, alias="singleChatOtherUserId")


class SingleChatCoolAppInstallEvent(SingleChatCoolAppEvent):
    EVENT_NAME: ClassVar[str] = "single_conversation_cool_app_install"
    event_type: Literal["single_conversation_cool_app_install"] = (
        "single_conversation_cool_app_install"
    )


class SingleChatCoolAppUninstallEvent(SingleChatCoolAppEvent):
    EVENT_NAME: ClassVar[str] = "single_conversation_cool_app_uninstall"
    event_type: Literal["single_conversation_cool_app_uninstall"] = (
        "single_conversation_cool_app_uninstall"
    )


class UserModifyOrgEvent(SubscriptionEvent):
    EVENT_NAME: ClassVar[str] = "user_modify_org"
    event_type: Literal["user_modify_org"] = "user_modify_org"

    time_stamp: int | None = Field(None, alias="timeStamp")
    user_ids: list[str] = Field(default_factory=list, alias="userId")
    diff_info: dict[str, Any] = Field(default_factory=dict, alias="diffInfo")


class UserAddOrgEvent(SubscriptionEvent):
    EVENT_NAME: ClassVar[str] = "user_add_org"
    event_type: Literal["user_add_org"] = "user_add_org"

    time_stamp: int | None = Field(None, alias="timeStamp")
    user_ids: list[str] = Field(default_factory=list, alias="userId")


class UserLeaveOrgEvent(SubscriptionEvent):
    EVENT_NAME: ClassVar[str] = "user_leave_org"
    event_type: Literal["user_leave_org"] = "user_leave_org"

    union_id: str | None = Field(None, alias="unionid")
    ding_id: str | None = Field(None, alias="dingId")
    user_id: str | None = Field(None, alias="userId")


class BpmsInstanceChangeEvent(SubscriptionEvent):
    EVENT_NAME: ClassVar[str] = "bpms_instance_change"
    event_type: Literal["bpms_instance_change"] = "bpms_instance_change"

    process_instance_id: str | None = Field(None, alias="processInstanceId")
    process_code: str | None = Field(None, alias="processCode")
    change_type: str | None = Field(None, alias="type")
    title: str | None = None
    create_time: str | int | None = Field(None, alias="createTime")
    finish_time: str | int | None = Field(None, alias="finishTime")
    business_id: str | None = Field(None, alias="businessId")
    staff_id: str | None = Field(None, alias="staffId")
    url: str | None = None
    version: str | None = None
    biz_category_id: str | None = Field(None, alias="bizCategoryId")
    business_type: str | None = Field(None, alias="businessType")


class BpmsTaskChangeEvent(BpmsInstanceChangeEvent):
    EVENT_NAME: ClassVar[str] = "bpms_task_change"
    event_type: Literal["bpms_task_change"] = "bpms_task_change"

    task_id: str | None = Field(None, alias="taskId")
    remark: str | None = None


class WorkflowInstanceChangeBroadcastEvent(SubscriptionEvent):
    EVENT_NAME: ClassVar[str] = "workflow_instance_change_broadcast"
    event_type: Literal["workflow_instance_change_broadcast"] = (
        "workflow_instance_change_broadcast"
    )

    result: str | None = None
    process_instance_id: str | None = Field(None, alias="processInstanceId")
    process_code: str | None = Field(None, alias="processCode")
    change_type: str | None = Field(None, alias="type")
    title: str | None = None
    create_time: str | int | None = Field(None, alias="createTime")
    finish_time: str | int | None = Field(None, alias="finshTime")
    business_id: str | None = Field(None, alias="businessId")
    staff_id: str | None = Field(None, alias="staffId")
    url: str | None = None
    version: str | None = None


class WorkflowTaskChangeBroadcastEvent(WorkflowInstanceChangeBroadcastEvent):
    EVENT_NAME: ClassVar[str] = "workflow_task_change_broadcast"
    event_type: Literal["workflow_task_change_broadcast"] = (
        "workflow_task_change_broadcast"
    )

    task_id: str | None = Field(None, alias="taskId")
    remark: str | None = None


SUBSCRIPTION_EVENTS: dict[str, type[SubscriptionEvent]] = {
    cls.EVENT_NAME: cls
    for cls in (
        ChatAddMemberEvent,
        ChatRemoveMemberEvent,
        ChatUpdateOwnerEvent,
        ChatUpdateTitleEvent,
        ChatQuitEvent,
        ChatDisbandEvent,
        RobotMessageRecallEvent,
        RobotMessageReadEvent,
        ChatTemplateChangeEvent,
        CoolAppInstallEvent,
        CoolAppUninstallEvent,
        SingleChatCoolAppInstallEvent,
        SingleChatCoolAppUninstallEvent,
        UserModifyOrgEvent,
        UserAddOrgEvent,
        UserLeaveOrgEvent,
        BpmsInstanceChangeEvent,
        BpmsTaskChangeEvent,
        WorkflowInstanceChangeBroadcastEvent,
        WorkflowTaskChangeBroadcastEvent,
    )
}
