from fastapi import APIRouter

from app.apis.v1.admin_routers import admin_router
from app.apis.v1.analysis_routers import analysis_router
from app.apis.v1.auth_routers import auth_router
from app.apis.v1.chatbot_routers import chatbot_router
from app.apis.v1.compat_routers import compat_router
from app.apis.v1.consultation_routers import consultation_router
from app.apis.v1.document_routers import document_router
from app.apis.v1.drug_routers import drug_router
from app.apis.v1.guide_routers import guide_router
from app.apis.v1.medication_routers import medication_router
from app.apis.v1.tts_routers import tts_router
from app.apis.v1.user_routers import user_router
from app.apis.v1.voice_routers import voice_router

v1_routers = APIRouter(prefix="/api/v1")
v1_routers.include_router(auth_router)
v1_routers.include_router(user_router)
v1_routers.include_router(chatbot_router)  # 챗봇 파트 (/chatbot)
v1_routers.include_router(voice_router)  # 음성 번호 명령 (/chatbot/voice-commands)
v1_routers.include_router(document_router)
v1_routers.include_router(medication_router)
v1_routers.include_router(drug_router)
v1_routers.include_router(analysis_router)
v1_routers.include_router(guide_router)
v1_routers.include_router(consultation_router)
v1_routers.include_router(tts_router)
v1_routers.include_router(admin_router)
v1_routers.include_router(compat_router)  # 프론트엔드(1주차 명세서) 호환 주소
