"""phone verification + OTP anti-spam

Revision ID: j8f3d2a5c61b
Revises: i7e1b2c4d95f
Create Date: 2026-06-22

Adds users.phone_verified (a number is login/WhatsApp-usable only after the
owner proves control via OTP) and OTP anti-spam/context columns on otp_codes
(last_sent_at for resend cooldown, send_count for a per-window cap, purpose to
stop a code minted for one flow being used in another).

Existing rows: phone_verified backfilled to TRUE for users who already have a
phone — these numbers were created/used under the old (login-or-register) OTP
flow, which itself proved control, so they are grandfathered as verified.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'j8f3d2a5c61b'
down_revision: Union[str, None] = 'i7e1b2c4d95f'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        'users',
        sa.Column('phone_verified', sa.Boolean(), server_default=sa.text('false'),
                  nullable=False),
    )
    # Grandfather existing phone owners: pre-existing numbers were established
    # through the old phone-OTP login (which proved control), so mark verified.
    op.execute("UPDATE users SET phone_verified = TRUE "
               "WHERE phone IS NOT NULL AND phone != ''")

    op.add_column('otp_codes', sa.Column('last_sent_at', sa.Float(), nullable=True))
    op.add_column('otp_codes',
                  sa.Column('send_count', sa.Integer(), server_default=sa.text('0'),
                            nullable=False))
    op.add_column('otp_codes', sa.Column('purpose', sa.String(), nullable=True))


def downgrade() -> None:
    op.drop_column('otp_codes', 'purpose')
    op.drop_column('otp_codes', 'send_count')
    op.drop_column('otp_codes', 'last_sent_at')
    op.drop_column('users', 'phone_verified')
