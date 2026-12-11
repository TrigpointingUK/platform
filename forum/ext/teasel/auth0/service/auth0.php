<?php
namespace teasel\auth0\service;

use OAuth\Common\Consumer\Credentials;
use OAuth\Common\Consumer\CredentialsInterface;
use OAuth\Common\Http\Client\ClientInterface;
use OAuth\Common\Http\Exception\TokenResponseException;
use OAuth\Common\Http\Uri\Uri;
use OAuth\Common\Http\Uri\UriInterface;
use OAuth\Common\Storage\TokenStorageInterface;
use OAuth\OAuth2\Service\AbstractService;
use OAuth\OAuth2\Token\StdOAuth2Token;

/**
 * Auth0 OpenID Connect client, built by phpBB's OAuth provider.
 *
 * On top of the generic OAuth 2.0 library this adds:
 *  - a random `state`, stored against the phpBB session and checked by
 *    provider::perform_auth_login(), so nobody can sign a visitor in to an
 *    account of their choosing (login CSRF);
 *  - PKCE, so an authorisation code taken from someone else's callback is
 *    useless;
 *  - one canonical redirect_uri, matching the callback URL registered in
 *    Auth0 even when phpBB was asked for the short "oauth_service=auth0".
 *
 * Auth0's access and refresh tokens are never stored: the forum only needs
 * the ID token, once, at sign-in.
 */
class auth0 extends AbstractService
{
    const SCOPE_OPENID = 'openid';
    const SCOPE_EMAIL = 'email';
    const SCOPE_PROFILE = 'profile';

    /** phpBB service name; also the callback's oauth_service value registered in Auth0 */
    const SERVICE_NAME = 'auth.provider.oauth.service.auth0';

    public function __construct(
        CredentialsInterface $credentials,
        ClientInterface $httpClient,
        TokenStorageInterface $storage,
        $scopes = [],
        ?UriInterface $baseApiUri = null,
        $apiVersion = ''
    ) {
        $credentials = new Credentials(
            $credentials->getConsumerId(),
            $credentials->getConsumerSecret(),
            self::canonical_callback_url($credentials->getCallbackUrl())
        );

        parent::__construct($credentials, $httpClient, $storage, $scopes, $baseApiUri, true);
    }

    /**
     * The callback URL with oauth_service set to the full service name.
     */
    public static function canonical_callback_url($url)
    {
        return preg_replace('/([?&]oauth_service=)[^&#]*/', '${1}' . self::SERVICE_NAME, (string) $url);
    }

    public static function domain()
    {
        return (string) getenv('AUTH0_DOMAIN');
    }

    public static function issuer()
    {
        return 'https://' . self::domain() . '/';
    }

    public function getAuthorizationEndpoint()
    {
        return new Uri('https://' . self::domain() . '/authorize');
    }

    public function getAccessTokenEndpoint()
    {
        return new Uri('https://' . self::domain() . '/oauth/token');
    }

    protected function getAuthorizationMethod()
    {
        return static::AUTHORIZATION_METHOD_HEADER_BEARER;
    }

    public function needsStateParameterInAuthUrl()
    {
        return true;
    }

    /**
     * Authorisation URL with state and a PKCE challenge.
     *
     * The state replaces any earlier one for this phpBB session, so only the
     * latest sign-in attempt can complete. Callers may pass their own state
     * (admin re-authentication does), and extra parameters such as prompt
     * and max_age.
     */
    public function getAuthorizationUri(array $additionalParameters = [])
    {
        $state = isset($additionalParameters['state']) ? (string) $additionalParameters['state'] : login_state::generate();

        $this->storage->clearAuthorizationState($this->service());
        $this->storage->storeAuthorizationState($this->service(), $state);

        $parameters = array_merge($additionalParameters, [
            'client_id'             => $this->credentials->getConsumerId(),
            'redirect_uri'          => $this->credentials->getCallbackUrl(),
            'response_type'         => 'code',
            'scope'                 => implode(' ', $this->scopes),
            'state'                 => $state,
            'code_challenge'        => login_state::code_challenge($this->code_verifier($state)),
            'code_challenge_method' => 'S256',
        ]);

        $url = clone $this->getAuthorizationEndpoint();
        foreach ($parameters as $key => $value) {
            $url->addToQuery($key, $value);
        }

        return $url;
    }

    /**
     * Exchange the code for tokens, proving with PKCE that we started this sign-in.
     *
     * The caller must already have checked $state against the stored value.
     * The tokens are returned but deliberately not stored.
     *
     * @throws TokenResponseException
     */
    public function requestAccessToken($code, $state = null)
    {
        if (!is_string($state) || $state === '') {
            throw new TokenResponseException('state is required');
        }

        $response = $this->httpClient->retrieveResponse(
            $this->getAccessTokenEndpoint(),
            [
                'grant_type'    => 'authorization_code',
                'code'          => $code,
                'redirect_uri'  => $this->credentials->getCallbackUrl(),
                'client_id'     => $this->credentials->getConsumerId(),
                'client_secret' => $this->credentials->getConsumerSecret(),
                'code_verifier' => $this->code_verifier($state),
            ],
            $this->getExtraOAuthHeaders()
        );

        return $this->parseAccessTokenResponse($response);
    }

    protected function code_verifier($state)
    {
        return login_state::code_verifier($state, $this->credentials->getConsumerSecret());
    }

    protected function parseAccessTokenResponse($responseBody)
    {
        $data = json_decode($responseBody, true);

        if (!is_array($data)) {
            throw new TokenResponseException('Unable to parse the token response.');
        } else if (isset($data['error'])) {
            throw new TokenResponseException('Token endpoint error: ' . $data['error']);
        } else if (!isset($data['access_token']) || !is_string($data['access_token'])) {
            throw new TokenResponseException('Token response has no access token.');
        }

        $token = new StdOAuth2Token();
        $token->setAccessToken($data['access_token']);

        if (isset($data['expires_in'])) {
            $token->setLifeTime($data['expires_in']);
        }

        unset($data['access_token'], $data['expires_in'], $data['refresh_token']);
        $token->setExtraParams($data);

        return $token;
    }

    protected function getExtraOAuthHeaders()
    {
        return ['Accept' => 'application/json'];
    }

    protected function getExtraApiHeaders()
    {
        return ['Accept' => 'application/json'];
    }
}
