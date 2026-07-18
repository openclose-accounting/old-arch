# Chart of Accounts
Documentation from Bukku about getting chart of accounts of a user: https://developers.bukku.my/lists#tag/Lists/paths/~1v2~1lists/post


Bukku API - Lists (v1.0)

Lists

Get Lists

post

/v2/lists

Authorizations:

BearerToken

 HTTP: BearerToken

Add Authorization header following the bearer format.

HTTP Authorization Scheme: bearer

Bearer format: Bearer <AccessToken>

Request Body schema: application/json

lists

required

Array of strings

Items Enum: "accounts" "asset_types" "classification_code_list" "company_addresses" "contact_addresses" "contact_groups" "contact_persons" "contacts" "countries" "currencies" "fields" "locations" "number_formats" "payment_methods" "price_levels" "product_detail" "product_detail_list" "product_groups" "product_list" "settings" "state_list" "stock_balances" "tag_groups" "tax_codes" "terms"

An array of specific strings needed for knowing which sub-endpoints to execute.

Value	Description

accounts	List of Accounts from Chart of Accounts.

classification_code_list	List of Product Classification Codes for MyInvois use, at Form Item's Classification Code field.

company_addresses	List of Addresses saved in Company Profile.

contact_addresses	List of Addresses for a Contact.

contact_groups	List of Contact Groups. For use when creating/updating a Contact.

contact_persons	List of Contact Persons for a Contact.

contacts	List of Contacts.

countries	List of Countries. For use when creating/updating a Contact.

currencies	List of Currencies as shown in currency selection lists. For use when creating/updating a Transaction/Contact.

fields	List of Custom Fields. For use when creating/updating a Transaction/Contact.

locations	List of Locations. For mapping the name of the Location of a Product/Form Item Line. Also used for reference when creating/updating a Contact's default stock buy/sell location.

number_formats	List of Number Formats. For use when creating/updating a Transaction.

payment_methods	List of Payment Methods. For use when populating Deposit Items when creating a Transaction.

price_levels	List of Price Levels. For use to label the Custom Price of a Product.

product_detail	Full details for a Product or Bundle.

product_detail_list	List of full details for up to 50 Products or Bundles.

product_groups	List of Product Groups. For use to set the group for a Products or Bundles.

product_list	List of Products and Bundles. Returns only commonly used fields. For full details, use product_detail or product_detail_list.

settings	List of values from Company Settings page.

state_list	List of Malaysia states for MyInvois use, at the Contact's State field.

stock_balances	List of Stock Balances for a Product.

tag_groups	List of Tags, grouped by their Tag Group.

tax_codes	List of Tax Codes. For use when creating/updating a Transaction.

terms	List of Payment Terms. For use when creating/updating a Transaction/Contact.

params

object

Params required for specific sub-endpoints that are called in the lists parameter.

Responses

200 OK

400 An error occurred, check the response for more information.

401 User is not authenticated.

403 User is not authorised to access the resource.

Request samples

Payload

Content type

application/json

Example

Accounts

Accounts

Copy

Expand allCollapse all

{

"lists": [

"accounts"

],

"params": { }

}

Response samples

200

Content type

application/json

Example

{
  "accounts": {
    "items": [
      {
        "id": 1,
        "code": "1000",
        "name": "Bank & Cash Accounts",
        "currency_code": "MYR",
        "currency": {
          "code": "MYR",
          "symbol": "RM"
        },
        "balance": 2372.33,
        "type": "current_assets",
        "parent_id": null,
        "system_type": "bank_cash",
        "is_locked": false,
        "is_archived": false,
        "children": [
          {
            "id": 1,
            "code": "1000",
            "name": "Bank & Cash Accounts",
            "currency_code": "MYR",
            "currency": {
              "code": "MYR",
              "symbol": "RM"
            },
            "balance": 2372.33,
            "type": "current_assets",
            "parent_id": null,
            "system_type": "bank_cash",
            "is_locked": false,
            "is_archived": false
          }
        ]
      }
    ]
  }
}

