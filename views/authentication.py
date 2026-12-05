
from pathlib import Path

import streamlit as st
from sqlalchemy.exc import SQLAlchemyError

from modules.auth import (
    register_user,
    authenticate_user
)


LOGO_PATH = (
    Path(__file__).resolve().parents[1]
    / "assets"
    / "logo.svg"
)


def render_login_form():
    st.subheader(
        "Welcome back",
        anchor=False,
        text_alignment="center"
    )

    st.caption(
        "Sign in to access your saved analyses.",
        text_alignment="center"
    )

    with st.form(
        "login_form",
        clear_on_submit=True,
        border=False
    ):
        username = st.text_input(
            "Username",
            placeholder="Enter your username",
            max_chars=32
        )

        password = st.text_input(
            "Password",
            placeholder="Enter your password",
            type="password",
            max_chars=128
        )

        submitted = st.form_submit_button(
            "Sign in",
            type="primary",
            width="stretch"
        )

    if submitted:
        try:
            user = authenticate_user(
                username,
                password
            )

            if user is None:
                st.error(
                    "Incorrect username or password."
                )
                return

            guest_workspace = {
                key: st.session_state[key]
                for key in (
                    "loaded_dataset",
                    "current_analysis"
                )
                if key in st.session_state
            }

            st.session_state.clear()
            st.session_state.update(guest_workspace)
            st.session_state["current_user"] = user

            if "loaded_dataset" in guest_workspace:
                st.switch_page("views/new_analysis.py")
            else:
                st.switch_page("views/overview.py")

        except SQLAlchemyError:
            st.error(
                "Database unavailable. Please try again."
            )


def render_registration_form():
    st.subheader(
        "Create your account",
        anchor=False,
        text_alignment="center"
    )

    st.caption(
        "Save your analyses and access them anytime.",
        text_alignment="center"
    )

    with st.form(
        "registration_form",
        clear_on_submit=True,
        border=False
    ):
        username = st.text_input(
            "Username",
            placeholder="Choose a username",
            max_chars=32,
            help="Use 3–32 letters, digits or underscores."
        )

        password = st.text_input(
            "Password",
            placeholder="Create a password",
            type="password",
            max_chars=128,
            help="At least 12 characters."
        )

        confirmation = st.text_input(
            "Confirm password",
            placeholder="Repeat your password",
            type="password",
            max_chars=128
        )

        submitted = st.form_submit_button(
            "Create account",
            type="primary",
            width="stretch"
        )

    if submitted:
        if password != confirmation:
            st.error("Passwords do not match.")
            return

        try:
            register_user(
                username,
                password
            )

            st.success(
                "Account created successfully. "
                "You can now sign in."
            )

        except ValueError as error:
            st.error(str(error))

        except SQLAlchemyError:
            st.error(
                "Database unavailable. Please try again."
            )


if st.session_state.get("current_user") is not None:
    st.switch_page("views/overview.py")


if "auth_requested_mode" in st.session_state:
    st.session_state["auth_mode"] = (
        st.session_state.pop("auth_requested_mode")
    )

if "auth_mode" not in st.session_state:
    st.session_state["auth_mode"] = "Sign in"


with st.container(horizontal_alignment="center"):

    with st.container(
        width=460,
        horizontal_alignment="center",
        gap="medium"
    ):
        st.image(
            str(LOGO_PATH),
            width=56
        )

        st.title(
            "MergeFlow",
            anchor=False,
            text_alignment="center"
        )

        st.caption(
            "Engineering intelligence",
            text_alignment="center"
        )

        with st.container(
            border=True,
            gap="medium"
        ):
            mode = st.segmented_control(
                "Authentication",
                ["Sign in", "Create account"],
                key="auth_mode",
                required=True,
                label_visibility="collapsed",
                width="stretch"
            )

            if mode == "Create account":
                render_registration_form()
            else:
                render_login_form()

            st.divider()

            if st.button(
                "Continue as guest",
                type="tertiary",
                width="stretch"
            ):
                if "loaded_dataset" in st.session_state:
                    st.switch_page("views/new_analysis.py")
                else:
                    st.switch_page("views/overview.py")

        st.caption(
            "MergeFlow · Engineering analytics platform",
            text_alignment="center"
        )
