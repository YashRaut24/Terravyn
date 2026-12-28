"""FastAPI route definitions delegating to backend.controllers.analysis_controller."""

from fastapi import APIRouter, Depends, status
from backend.controllers import analysis_controller
from backend.middleware.auth import get_current_user
from backend.middleware.rate_limit import enforce_create_rate_limit, enforce_what_if_rate_limit
from backend.models.schemas import Analysis, AnalysisComment, AnalysisFeedbackResponse, AnalysisListResponse, ObservabilitySummary, ShareLinkListItem, ShareLinkResponse, TraceEvent, WhatIfResponse

router = APIRouter(
    prefix="/analyses",
    tags=["analyses"],
    dependencies=[Depends(get_current_user)],
)

ws_router = APIRouter(
    prefix="/analyses",
    tags=["analyses"],
)

router.add_api_route('', analysis_controller.create_analysis, methods=["POST"], response_model=Analysis, status_code=status.HTTP_201_CREATED, dependencies=[Depends(enforce_create_rate_limit)])
router.add_api_route('', analysis_controller.list_analyses, methods=["GET"], response_model=AnalysisListResponse)
router.add_api_route('/observability', analysis_controller.get_observability, methods=["GET"], response_model=ObservabilitySummary)
router.add_api_route('/{analysis_id}', analysis_controller.get_analysis, methods=["GET"], response_model=Analysis)
router.add_api_route('/{analysis_id}/traces', analysis_controller.get_analysis_traces, methods=["GET"], response_model=list[TraceEvent])
router.add_api_route('/{analysis_id}/stream', analysis_controller.stream_analysis, methods=["GET"])
router.add_api_route('/{analysis_id}/approve', analysis_controller.approve_analysis, methods=["POST"], response_model=Analysis)
router.add_api_route('/{analysis_id}/reject', analysis_controller.reject_analysis, methods=["POST"], response_model=Analysis)
router.add_api_route('/{analysis_id}/cancel', analysis_controller.cancel_analysis, methods=["POST"], response_model=Analysis)
router.add_api_route('/{analysis_id}/rerun', analysis_controller.rerun_analysis, methods=["POST"], response_model=Analysis, dependencies=[Depends(enforce_create_rate_limit)])
router.add_api_route('/{analysis_id}', analysis_controller.delete_analysis, methods=["DELETE"])
router.add_api_route('/{analysis_id}/what-if', analysis_controller.what_if_pricing, methods=["POST"], response_model=WhatIfResponse, dependencies=[Depends(enforce_what_if_rate_limit)])
router.add_api_route('/{analysis_id}/share', analysis_controller.create_analysis_share_link, methods=["POST"], response_model=ShareLinkResponse, status_code=status.HTTP_201_CREATED)
router.add_api_route('/{analysis_id}/shares', analysis_controller.list_analysis_share_links, methods=["GET"], response_model=list[ShareLinkListItem])
router.add_api_route('/{analysis_id}/shares/{share_id}', analysis_controller.delete_analysis_share_link, methods=["DELETE"])
router.add_api_route('/{analysis_id}/weights', analysis_controller.update_analysis_weights, methods=["PATCH"], response_model=Analysis)
router.add_api_route('/{analysis_id}/feedback', analysis_controller.read_analysis_feedback, methods=["GET"], response_model=AnalysisFeedbackResponse)
router.add_api_route('/{analysis_id}/feedback', analysis_controller.save_analysis_feedback, methods=["PUT"], response_model=AnalysisFeedbackResponse)
router.add_api_route('/{analysis_id}/claims/dispute', analysis_controller.save_claim_dispute, methods=["PUT"], response_model=AnalysisFeedbackResponse)
router.add_api_route('/{analysis_id}/comments', analysis_controller.read_analysis_comments, methods=["GET"], response_model=list[AnalysisComment])
router.add_api_route('/{analysis_id}/comments', analysis_controller.post_analysis_comment, methods=["POST"], response_model=AnalysisComment, status_code=status.HTTP_201_CREATED)
router.add_api_route('/{analysis_id}/comments/{comment_id}', analysis_controller.remove_analysis_comment, methods=["DELETE"])
ws_router.add_api_websocket_route('/{analysis_id}/comments/ws', analysis_controller.websocket_analysis_comments)
