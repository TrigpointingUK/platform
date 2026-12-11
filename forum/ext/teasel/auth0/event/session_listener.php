<?php
namespace teasel\auth0\event;

use phpbb\request\request_interface;
use Symfony\Component\EventDispatcher\EventSubscriberInterface;
use teasel\auth0\service\client_ip;

/**
 * Gives phpBB the visitor's real IP address instead of the load balancer's.
 *
 * Kept apart from the main subscriber because it runs inside
 * session_begin(), before most services are ready.
 */
class session_listener implements EventSubscriberInterface
{
    /** @var request_interface */
    protected $request;

    public function __construct(request_interface $request)
    {
        $this->request = $request;
    }

    public static function getSubscribedEvents()
    {
        return [
            'core.session_ip_after' => 'use_visitor_ip',
        ];
    }

    public function use_visitor_ip($event)
    {
        $event['ip'] = client_ip::resolve($event['ip'], $this->request->header('CF-Connecting-IP'));
    }
}
