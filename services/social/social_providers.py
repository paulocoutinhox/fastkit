from enums.social_provider import SocialProvider
from services.social.apple_login_provider import AppleLoginProvider
from services.social.discord_login_provider import DiscordLoginProvider
from services.social.facebook_login_provider import FacebookLoginProvider
from services.social.git_hub_login_provider import GitHubLoginProvider
from services.social.google_login_provider import GoogleLoginProvider
from services.social.instagram_login_provider import InstagramLoginProvider
from services.social.linked_in_login_provider import LinkedInLoginProvider
from services.social.microsoft_login_provider import MicrosoftLoginProvider
from services.social.social_login_provider import SocialLoginProvider

PROVIDERS: dict[SocialProvider, SocialLoginProvider] = {
    SocialProvider.GOOGLE: GoogleLoginProvider(),
    SocialProvider.APPLE: AppleLoginProvider(),
    SocialProvider.FACEBOOK: FacebookLoginProvider(),
    SocialProvider.INSTAGRAM: InstagramLoginProvider(),
    SocialProvider.GITHUB: GitHubLoginProvider(),
    SocialProvider.LINKEDIN: LinkedInLoginProvider(),
    SocialProvider.MICROSOFT: MicrosoftLoginProvider(),
    SocialProvider.DISCORD: DiscordLoginProvider(),
}
