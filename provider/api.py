"""Powershop API client using Firebase auth and GraphQL."""
import asyncio
import uuid
import logging
import re
from calendar import monthrange
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo
from typing import Any, Dict, List, Optional

import aiohttp

from .const import (
    BRAND,
    BRAND_GQL,
    EMAIL_CONNECTOR_URL,
    FIREBASE_API_KEY,
    FIREBASE_REFRESH_URL,
    FIREBASE_SIGN_IN_URL,
    GRAPHQL_URL,
    OTP_VALIDATOR_URL,
)

_LOGGER = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# GraphQL queries
# ---------------------------------------------------------------------------

_ACCOUNT_VIEWER_QUERY = """
query accountViewer($allowedBrandCodes: [BrandChoices]) {
  viewer {
    accounts(allowedBrandCodes: $allowedBrandCodes) {
      number
      status
      ... on AccountType {
        id
        number
        properties {
          id
          address
        }
      }
    }
  }
}
"""

_ACCOUNT_QUERY = """
fragment AccountBalanceFragment on AccountType {
  balance(includeAllLedgers: true)
}

query Account($accountNumber: String!) {
  account(accountNumber: $accountNumber) {
    id
    ...AccountBalanceFragment
    overdueBalance
    billingOptions {
      nextBillingDate
      currentBillingPeriodStartDate
      currentBillingPeriodEndDate
    }
  }
}
"""

_MEASUREMENTS_QUERY = """
query measurements(
  $accountNumber: String!
  $propertyId: ID!
  $last: Int
  $endOn: Date
  $readingFrequencyType: ReadingFrequencyType!
) {
  account(accountNumber: $accountNumber) {
    id
    property(id: $propertyId) {
      id
      measurements(
        last: $last
        endOn: $endOn
        timezone: "Pacific/Auckland"
        utilityFilters: [{
          electricityFilters: {
            readingDirection: CONSUMPTION
            readingQuality: COMBINED
            readingFrequencyType: $readingFrequencyType
          }
        }]
      ) {
        ... on MeasurementConnection {
          edges {
            node {
              value
              readAt
              ... on IntervalMeasurementType {
                startAt
                endAt
              }
              metaData {
                utilityFilters {
                  ... on ElectricityFiltersOutput {
                    readingQuality
                  }
                }
                statistics {
                  type
                  value
                  costInclTax {
                    estimatedAmount
                  }
                }
              }
            }
          }
        }
      }
    }
  }
}
"""
class ProviderHTTPError(Exception):
    def __init__(self, step, status):
        self.step = step
        self.status = int(status)
        super().__init__(step, self.status)


class AuthError(Exception):
    """Raised when authentication fails (email not found, token expired, etc.)."""


class OTPError(Exception):
    """Raised when OTP verification fails."""

class PowershopAPIClient:
    """Client for Powershop using Firebase email-OTP auth and GraphQL."""

    def __init__(self, refresh_token: Optional[str] = None) -> None:
        self.refresh_token = refresh_token
        self._id_token: Optional[str] = None
        self._id_token_expires_at: Optional[datetime] = None
        self._session: Optional[aiohttp.ClientSession] = None
        self._tou_supported = True

    # ------------------------------------------------------------------
    # Session management
    # ------------------------------------------------------------------

    async def _get_session(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            timeout = aiohttp.ClientTimeout(total=30)
            self._session = aiohttp.ClientSession(timeout=timeout)
        return self._session

    async def close(self) -> None:
        if self._session and not self._session.closed:
            await self._session.close()

    # ------------------------------------------------------------------
    # OTP authentication (step 1 + step 2)
    # ------------------------------------------------------------------

    async def send_otp(self, email: str) -> str:
        """Send a sign-in OTP to *email*. Returns the journeyId."""
        journey_id = str(uuid.uuid4())
        session = await self._get_session()
        payload = {
            "email": email,
            "brand": BRAND,
            "redirectUrl": "https://app.powershop.nz",
            "journeyId": journey_id,
            "otpEnabled": True,
        }
        async with session.post(
            EMAIL_CONNECTOR_URL,
            allow_redirects=False,
            json=payload,
            headers={"content-type": "application/json", "X-Client-Platform": "web"},
        ) as resp:
            if not 200 <= resp.status < 300:
                raise ProviderHTTPError("email request", resp.status)
        return journey_id

    async def verify_otp(self, email: str, otp: str, journey_id: str) -> Dict[str, str]:
        """Verify *otp* and return ``{"id_token": ..., "refresh_token": ...}``."""
        session = await self._get_session()
        payload = {
            "email": email,
            "otp": otp,
            "brand": BRAND,
            "journeyId": journey_id,
        }
        async with session.post(
            OTP_VALIDATOR_URL,
            allow_redirects=False,
            json=payload,
            headers={"content-type": "application/json", "X-Client-Platform": "web"},
        ) as resp:
            if not 200 <= resp.status < 300:
                raise ProviderHTTPError("email verification", resp.status)
            data = await resp.json()
            custom_token = data.get("customToken")
            if not custom_token:
                raise OTPError("No custom token returned by OTP validator")

        return await self._exchange_custom_token(custom_token)

    # ------------------------------------------------------------------
    # Firebase token management
    # ------------------------------------------------------------------

    async def _exchange_custom_token(self, custom_token: str) -> Dict[str, str]:
        """Exchange a Firebase custom token for an ID token + refresh token."""
        session = await self._get_session()
        async with session.post(
            f"{FIREBASE_SIGN_IN_URL}?key={FIREBASE_API_KEY}",
            allow_redirects=False,
            json={"token": custom_token, "returnSecureToken": True},
        ) as resp:
            if not 200 <= resp.status < 300:
                raise ProviderHTTPError("token exchange", resp.status)
            data = await resp.json()
            id_token = data["idToken"]
            refresh_token = data["refreshToken"]
            expires_in = int(data.get("expiresIn", 3600))

        self._id_token = id_token
        self.refresh_token = refresh_token
        self._id_token_expires_at = datetime.now() + timedelta(seconds=expires_in - 60)
        return {"id_token": id_token, "refresh_token": refresh_token}

    async def _refresh_id_token(self) -> None:
        """Use the stored refresh token to obtain a fresh ID token."""
        if not self.refresh_token:
            raise AuthError("No refresh token – re-authentication required")
        session = await self._get_session()
        async with session.post(
            f"{FIREBASE_REFRESH_URL}?key={FIREBASE_API_KEY}",
            allow_redirects=False,
            data={"grant_type":"refresh_token","refresh_token":self.refresh_token},
            headers={"content-type": "application/x-www-form-urlencoded"},
        ) as resp:
            data = await resp.json()
            if not resp.ok:
                raise AuthError(f"Token refresh failed")
            self._id_token = data["id_token"]
            self.refresh_token = data["refresh_token"]
            expires_in = int(data.get("expires_in", 3600))
            self._id_token_expires_at = datetime.now() + timedelta(seconds=expires_in - 60)

    async def _ensure_valid_token(self) -> str:
        """Return a valid ID token, refreshing if necessary."""
        if (
            self._id_token is None
            or self._id_token_expires_at is None
            or datetime.now() >= self._id_token_expires_at
        ):
            await self._refresh_id_token()
        return self._id_token

    # ------------------------------------------------------------------
    # GraphQL
    # ------------------------------------------------------------------

    async def _graphql(
        self, query: str, variables: Optional[Dict[str, Any]] = None
    ) -> Dict[str, Any]:
        """Execute a GraphQL query against the Powershop API."""
        id_token = await self._ensure_valid_token()
        session = await self._get_session()
        payload: Dict[str, Any] = {"query": query}
        if variables:
            payload["variables"] = variables
        async with session.post(
            GRAPHQL_URL,
            allow_redirects=False,
            json=payload,
            headers={
                "Authorization": f"Bearer {id_token}",
                "content-type": "application/json",
            },
        ) as resp:
            if not 200 <= resp.status < 300:
                raise ProviderHTTPError("account query", resp.status)
            data = await resp.json(content_type=None)
        if "errors" in data:
            raise ValueError(data["errors"][0].get("message", "GraphQL error"))
        return data.get("data", {})

    # ------------------------------------------------------------------
    # High-level data methods
    # ------------------------------------------------------------------

    async def get_account_info(self) -> Dict[str, Any]:
        """Return viewer + account list (account numbers, property IDs)."""
        return await self._graphql(
            _ACCOUNT_VIEWER_QUERY, {"allowedBrandCodes": [BRAND_GQL]}
        )

    async def get_account_data(self, account_number: str) -> Dict[str, Any]:
        """Return balance and billing info for *account_number*."""
        data = await self._graphql(_ACCOUNT_QUERY, {"accountNumber": account_number})
        return data.get("account", {})

    async def get_measurements(
        self,
        account_number: str,
        property_id: str,
        last: int,
        end_on: str,
        freq: str,
    ) -> List[Dict[str, Any]]:
        """Return measurement nodes for the given interval.

        *freq* is one of ``HOUR_INTERVAL``, ``DAY_INTERVAL``, ``MONTH_INTERVAL``.
        """
        data = await self._graphql(
            _MEASUREMENTS_QUERY,
            {
                "accountNumber": account_number,
                "propertyId": property_id,
                "last": last,
                "endOn": end_on,
                "readingFrequencyType": freq,
            },
        )
        measurements = (
            data.get("account", {})
            .get("property", {})
            .get("measurements", {})
        )
        if isinstance(measurements, dict):
            return [e["node"] for e in measurements.get("edges", []) if e.get("node")]
        return []

_VOUCHERS_QUERY = """
query vouchersForAccount(
  $accountNumber: ID!
  $availableBeforeDate: Date
  $availableFromDate: Date
) {
  vouchersForAccount(
    accountNumber: $accountNumber
    redeemableOnly: true
    first: 100
    availableBeforeDate: $availableBeforeDate
    availableFromDate: $availableFromDate
  ) {
    edges {
      node {
        id
        displayName
        availableFrom
        purchasedAt
        voucherValue
        balance
        redemptions {
          claimedAt
          credit {
            grossAmount
          }
        }
      }
    }
    pageInfo {
      hasNextPage
      endCursor
    }
  }
}
"""
