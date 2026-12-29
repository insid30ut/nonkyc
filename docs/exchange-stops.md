# Exchange-hosted stops on NonKYC

Checked 2026-12-29 against public sources. No order was placed and no API key was used.

## Verdict

NonKYC has exchange-hosted trigger orders, and its website can create one that acts as a stop loss. **The published API does not document a way to create one.** It documents listing and cancelling them only.

The live lock stays on. This change adds no stop-order adapter, because its placement request would be a guess and mocks would only confirm that guess.

## Confirmed

| Finding | Source |
| --- | --- |
| BTC/USDT has `allowTriggerOrders: true`. So do 49 of 233 active USDT markets, and 56 of all 326 markets. | [`/market/info`](https://api.nonkyc.io/api/v2/market/info?symbol=BTC_USDT), [`/market/getlist`](https://api.nonkyc.io/api/v2/market/getlist) |
| The BTC/USDT page has a Trigger Order form: trigger event (Less Than or Greater Than), trigger price, Buy or Sell, Limit or Market, quantity, order price, and "Quantity is Maximum". Less Than + Sell + Market describes a stop loss. The form was opened, not submitted. | [Market page](https://nonkyc.io/market/BTC_USDT) |
| `GET /account/orders?type=trigger` lists trigger orders with status `active`, `triggered` or `cancelled`. Trigger rows add `triggerPrice`, `triggerType`, `quantityIsMax` and `type` (LIMIT or MARKET). | [REST spec 1.5.0](https://api.nonkyc.io/openapi.json) |
| `POST /cancelorder` with `type: "stop"` cancels a trigger order, by exchange order ID only. | REST spec |

## Placement is not documented

| Source | What it accepts |
| --- | --- |
| REST `POST /createorder` | `type` is `limit` or `market`. Fields: `symbol`, `side`, `type`, `quantity`, `price`, `userProvidedId`, `strictValidate`. No trigger field. It is the only order-creation path in the spec. |
| [WebSocket](https://api.nonkyc.io/wsapi.json) `newOrder` | The same types and fields. No trigger placement, listing or cancellation method. |
| [nonkycApi.js](https://github.com/NonKYCExchange/nonkycapinode-main/blob/main/nonkycApi.js) | Limit and market only |
| [xApiHmac.js](https://github.com/NonKYCExchange/nonkycapinodehmac-main/blob/main/xApiHmac.js) | No stop or trigger text. `type` defaults to limit |
| [wsapiClass.js](https://github.com/NonKYCExchange/websocketapiexample-main/blob/main/wsapiClass.js) | No stop or trigger parameter. `type` defaults to limit |
| [nonkyc.py](https://github.com/NonKYCExchange/NonKycPythonApiClient-master/blob/main/nonkyc.py) | Limit or market |
| [Hummingbot connector](https://github.com/NonKYCExchange/hummingbot/blob/master/hummingbot/connector/exchange/nonkyc/nonkyc_exchange.py) | Limit and market |

The spec does not say that unknown fields are rejected. Sending guessed trigger fields to `/createorder` could therefore place an ordinary order. Do not probe it that way.

The website form must submit somewhere, but that request was not inspected. An undocumented website request would not be a sound basis for protecting money.

Not read: the example scripts, the rest of the Hummingbot fork, and the organization's three similarly named repositories without the `-main` or `-master` suffix.

## Likely, but unproven

- **Surviving a disconnect.** The exchange lists trigger orders per account, which suggests it holds them itself. Neither spec mentions cancelling orders on disconnect. Nothing explicitly promises they survive.
- **Balance is checked when the trigger fires.** The form says "Quantity is Maximum" can create a smaller order if the balance is short. That suggests the coins may not be reserved, so another sell could leave the stop short.

## Gaps that matter to Vector

- Trigger rows describe `userProvidedId` as a standard-order field. A timed-out placement may not be matchable by client ID, which risks a missing or duplicate stop.
- No edit call is documented. Moving a stop would mean cancel and recreate (unprotected in between) or create and cancel (briefly two stops).
- The spec does not say whether `/cancelallorders` also removes trigger orders. Emergency Stop must preserve stops, so it must not use that call until this is known.
- WebSocket reports do not mention trigger orders. Plan on REST polling to confirm one exists.
- The price that fires a trigger (last, bid or ask) is not stated. Neither is what happens if the resulting order is below the market minimum.
- Pairs without `allowTriggerOrders` could not have hosted stops and would have to stay paper only.

## What still needs a real account

First, NonKYC needs to answer (support@nonkyc.io):

1. Is there a supported API request to create a trigger order? What are its path, fields, errors and key permission?
2. Which price fires it, and does it reserve the balance?
3. Does it accept a client ID? Does `/cancelallorders` affect it?

If placement is supported, these checks need a real account, small amounts, and Kevin's explicit approval:

1. Create one Less Than + Sell + Market trigger through the API and find it with `GET /account/orders?type=trigger`.
2. Disconnect every client, wait, reconnect from a new session, and confirm it is still active.
3. Let one fire while the bot is offline. Record the trigger price, fill and fees.
4. Repeat with a partly filled buy, a competing profit exit, and a balance below the stop quantity.
5. Test replacement, cancellation racing a trigger, a timed-out placement, and `/cancelallorders`.

Checks 2 and 3 could be done with a trigger created by hand on the website. That would test persistence, but it would not unblock the bot without API placement.

Only after placement is documented should an adapter be written, with mock tests for its own logic. Passing mocks would not lift the live lock.
