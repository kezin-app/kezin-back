from app.common.localization.service import translate
from app.common.pagination.exceptions import InvalidSortKeyError
from app.common.pagination.schemas import BaseListRequest, SortingMethod
from app.common.pagination.utils import build_pagination_meta, pagination_offset
from app.modules.catalogs.application.dto import LanguageDto, LanguagePageDto
from app.modules.catalogs.domain.rules.languages import LANGUAGE_CODES, language_name_key
from app.modules.catalogs.domain.rules.list_sorting import LANGUAGE_SORT_KEYS


class ListLanguagesUseCase:
    """`catalogs_list_languages` (catalogs.yaml; BRQ-03 S3.1, 4.7; Decision Q-EVENT-LANG).

    Guest-callable. No table: the four `SpokenLanguage` codes in the order kk, ru, en, other
    (Decision D-12), named by the localization keys `language_<code>` in the request language.
    Sort key: `position`; any other is INVALID_SORT_KEY.
    """

    async def execute(self, request: BaseListRequest) -> LanguagePageDto:
        if request.sort_key not in LANGUAGE_SORT_KEYS:
            raise InvalidSortKeyError(request.sort_key, list(LANGUAGE_SORT_KEYS))
        codes = (
            LANGUAGE_CODES
            if request.sorting_method == SortingMethod.ASC
            else tuple(reversed(LANGUAGE_CODES))
        )
        offset = pagination_offset(request)
        page = codes[offset : offset + request.limit]
        return LanguagePageDto(
            items=tuple(
                LanguageDto(code=code, name=translate(language_name_key(code))) for code in page
            ),
            pagination=build_pagination_meta(
                page=request.page_number, limit=request.limit, total_items=len(codes)
            ),
        )
